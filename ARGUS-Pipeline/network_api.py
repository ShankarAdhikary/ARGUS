"""Scoped network views and relationship evidence."""

from fastapi import APIRouter, Depends, HTTPException, Query
from auth_security import get_current_user

router = APIRouter()

@router.get("/api/v1/network/accused")
async def get_accused_network(
    accused_name: str,
    contact_limit: int = 15,
    case_id: str | None = Query(default=None),
    justification: str | None = Query(default=None),
    before: str | None = Query(default=None, description="ISO timestamp/date snapshot cutoff"),
    current_user: dict = Depends(get_current_user),
):
    from main import neo4j_driver, enforce_case_access, search_scope, log_action, _safe_detail, node_in_scope, path_in_scope, SUSPECT_IN_SCOPE
    try:
        enforce_case_access(case_id, justification, current_user)
        scope = search_scope(current_user)
        fir_query = """
        MATCH (s:Suspect {id: $name})-[link:LINKED_TO_FIR]->(f:FIR)
        WHERE $before IS NULL OR f.date <= $before
        RETURN s.id AS accused, collect({id: f.id, jurisdiction: f.jurisdiction,
          source_record_id: link.source_record_id, source_file_id: link.source_file_id,
          source_line: link.source_line, confidence: link.confidence}) AS firs
        """
        # The suspect's own handsets and who those handsets call. Without this
        # the person view is only a star of FIRs, with no path into the call
        # network that the rest of the analytics is built on.
        phone_query = """
        MATCH (s:Suspect {id: $name})-[:USES_PHONE]->(p:Phone)
        RETURN collect(DISTINCT p.id) AS phones
        """
        contact_query = """
        MATCH (s:Suspect {id: $name})-[:USES_PHONE]->(p:Phone)-[c:CALLED]-(other:Phone)
        WHERE $before IS NULL OR c.timestamp <= $before
        WITH p.id AS source, other.id AS target, count(c) AS calls
        ORDER BY calls DESC
        LIMIT $limit
        RETURN source, target, calls
        """
        with neo4j_driver.session() as session:
            record = session.run(fir_query, name=accused_name, before=before).single()
            all_firs = record["firs"] if record else []

            if scope is not None:
                # A scoped officer only sees a person through FIRs in their own jurisdiction. Someone who exists
                # only elsewhere gets the same answer as someone who does not exist, so this can't be used to
                # probe what lies outside the officer's scope (and no 403 that would confirm it).
                firs = [f["id"] for f in all_firs if f["jurisdiction"] == scope]
                if not firs:
                    log_action(current_user, action="view_accused_network", resource=f"accused:{accused_name[:80]}",
                               extra={"jurisdiction_filter": scope, "in_scope_firs": 0})
                    return {"status": "success", "message": "No results in your jurisdiction."}
            else:
                firs = [f["id"] for f in all_firs]
            fir_sources = {f["id"]: {key: f.get(key) for key in ("source_record_id", "source_file_id", "source_line", "confidence")}
                           for f in all_firs if f["id"] in firs}

            phones = session.run(phone_query, name=accused_name).single()
            phones = phones["phones"] if phones else []
            contacts = [
                {"source": r["source"], "target": r["target"], "calls": r["calls"]}
                for r in session.run(contact_query, name=accused_name, limit=contact_limit, before=before)
            ]

            log_action(current_user, action="view_accused_network", resource=f"accused:{accused_name[:80]}",
                       extra={"jurisdiction_filter": scope, "in_scope_firs": len(firs)})
            if firs or phones:
                return {
                    "status": "success",
                    "accused": accused_name,
                    "total_firs": len(firs),
                    "linked_firs": firs,
                    "linked_fir_sources": fir_sources,
                    "phones": phones,
                    "phone_contacts": contacts,
                }
            return {"status": "success", "message": "No connections found in graph."}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=503, detail=_safe_detail(e)) from e


@router.get("/api/v1/network/path")
async def get_network_path(
    source: str,
    target: str,
    case_id: str | None = Query(default=None),
    justification: str | None = Query(default=None),
    current_user: dict = Depends(get_current_user),
):
    from main import neo4j_driver, enforce_case_access, search_scope, log_action, _safe_detail, node_in_scope, path_in_scope, SUSPECT_IN_SCOPE
    enforce_case_access(case_id, justification, current_user)
    scope = search_scope(current_user)
    query = """
    MATCH path = shortestPath((a {id: $source})-[*..6]-(b {id: $target}))
    WITH nodes(path) AS path_nodes, relationships(path) AS path_edges
    RETURN
      [n IN path_nodes | {label: head(labels(n)), id: n.id}] AS raw_nodes,
      [n IN path_nodes | {
        id: (CASE WHEN head(labels(n)) = 'Suspect' THEN 'person' ELSE toLower(head(labels(n))) END) + ':' + coalesce(n.id, elementId(n)),
        label: coalesce(n.id, elementId(n)),
        type: CASE WHEN head(labels(n)) = 'Suspect' THEN 'person' ELSE toLower(head(labels(n))) END
      }] AS nodes,
      [r IN path_edges | {
        id: elementId(r),
        source: (CASE WHEN head(labels(startNode(r))) = 'Suspect' THEN 'person' ELSE toLower(head(labels(startNode(r)))) END) + ':' + startNode(r).id,
        target: (CASE WHEN head(labels(endNode(r))) = 'Suspect' THEN 'person' ELSE toLower(head(labels(endNode(r)))) END) + ':' + endNode(r).id,
        label: type(r),
        direct: true,
        source_record_id: r.source_record_id,
        source_file_id: r.source_file_id,
        source_line: r.source_line,
        confidence: r.confidence
      }] AS edges
    """
    with neo4j_driver.session() as session:
        # A scoped officer only gets paths whose end points and every person/FIR on the way lie in their jurisdiction;
        # anything else answers exactly like "no path", so the API cannot be used to probe other jurisdictions.
        allowed = node_in_scope(session, source, scope) and node_in_scope(session, target, scope)
        record = session.run(query, source=source, target=target).single() if allowed else None
        if record and not path_in_scope(session, record["raw_nodes"], scope):
            record = None
    log_action(
        current_user,
        action="find_network_path",
        resource=f"{source}->{target}",
        justification=justification,
        extra={"jurisdiction_filter": scope, "found": bool(record)},
    )
    if not record:
        raise HTTPException(status_code=404, detail="No path found within six hops.")
    return {"status": "success", "source": source, "target": target, "nodes": record["nodes"], "edges": record["edges"]}

@router.get("/api/v1/network/phone")
async def get_phone_network(
    phone_number: str,
    case_id: str | None = Query(default=None),
    justification: str | None = Query(default=None),
    current_user: dict = Depends(get_current_user),
):
    from main import neo4j_driver, enforce_case_access, search_scope, log_action, _safe_detail, node_in_scope, path_in_scope, SUSPECT_IN_SCOPE
    try:
        enforce_case_access(case_id, justification, current_user)
        scope = search_scope(current_user)
        query = """
        MATCH (p:Phone {id: $phone})-[c:CALLED]-(connected:Phone)
        RETURN connected.id AS connected_phone, c.duration AS duration, c.timestamp AS timestamp,
               c.source_record_id AS source_record_id, c.source_file_id AS source_file_id,
               c.source_line AS source_line, c.confidence AS confidence
        """
        # A handset with no call records can still be attributed to suspects.
        # Returning only CALLED edges made such phones look unconnected even
        # when the graph knew exactly who used them.
        user_query = f"""
        MATCH (s:Suspect)-[:USES_PHONE]->(p:Phone {{id: $phone}})
        WHERE $scope IS NULL OR {SUSPECT_IN_SCOPE}
        RETURN collect(DISTINCT s.id) AS users
        """
        with neo4j_driver.session() as session:
            users_row = session.run(user_query, phone=phone_number, scope=scope).single()
            users = users_row["users"] if users_row else []
            # A scoped officer sees a handset only through suspects with FIRs in their jurisdiction. Anyone else's
            # phone answers like an unknown number (no 403 that would confirm it exists).
            visible = scope is None or bool(users)
            connections = []
            if visible:
                connections = [{key: row.get(key) for key in ("connected_phone", "duration", "timestamp", "source_record_id",
                                                      "source_file_id", "source_line", "confidence")}
                               for row in session.run(query, phone=phone_number)]
            log_action(current_user, action="view_phone_network", resource=f"phone:{phone_number[:40]}", justification=justification,
                       extra={"jurisdiction_filter": scope, "in_scope": visible})

            return {
                "status": "success",
                "phone": phone_number,
                "total_connections": len(connections),
                "connections": connections,
                "users": users,
            }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=503, detail=_safe_detail(e)) from e

@router.get("/api/v1/network/financial")
async def get_financial_network(
    account_id: str,
    case_id: str | None = Query(default=None),
    justification: str | None = Query(default=None),
    current_user: dict = Depends(get_current_user),
):
    """Return direct transaction partners for a FinancialAccount node."""
    from main import neo4j_driver, enforce_case_access, search_scope, log_action, _safe_detail, node_in_scope, path_in_scope, SUSPECT_IN_SCOPE
    try:
        enforce_case_access(case_id, justification, current_user)
        scope = search_scope(current_user)
        query = """
        MATCH (a:FinancialAccount {id: $account_id})-[t:TRANSACTED_WITH]-(partner:FinancialAccount)
        RETURN partner.id AS partner_id, t.amount AS amount, t.direction AS direction,
               t.timestamp AS timestamp, t.transaction_id AS transaction_id,
               t.source_record_id AS source_record_id, t.source_file_id AS source_file_id,
               t.source_line AS source_line, t.confidence AS confidence
        ORDER BY t.timestamp DESC
        LIMIT 50
        """
        # The suspect(s) recorded as holding this account (HOLDS_ACCOUNT), limited to those in the caller's jurisdiction.
        suspect_query = f"""
        MATCH (s:Suspect)-[:HOLDS_ACCOUNT]->(:FinancialAccount {{id: $account_id}})
        WHERE $scope IS NULL OR {SUSPECT_IN_SCOPE}
        RETURN collect(DISTINCT s.id) AS suspects
        """
        with neo4j_driver.session() as session:
            suspects_row = session.run(suspect_query, account_id=account_id, scope=scope).single()
            suspects = suspects_row["suspects"] if suspects_row else []
            # Accounts have no FIR link of their own: a scoped officer sees one only through an in-scope holder.
            visible = scope is None or bool(suspects)
            result = session.run(query, account_id=account_id) if visible else []
            transactions = [
                {
                    "partner_id": row["partner_id"],
                    "amount": row["amount"],
                    "direction": row["direction"],
                    "timestamp": row["timestamp"],
                    "transaction_id": row["transaction_id"],
                    "source_record_id": row.get("source_record_id"),
                    "source_file_id": row.get("source_file_id"),
                    "source_line": row.get("source_line"),
                    "confidence": row.get("confidence"),
                }
                for row in result
            ]
        log_action(
            current_user,
            action="view_financial_network",
            resource=f"account:{account_id}",
            justification=justification,
            extra={"jurisdiction_filter": scope, "in_scope": visible},
        )
        return {
            "status": "success",
            "account_id": account_id,
            "total_transactions": len(transactions),
            "transactions": transactions,
            "linked_suspects": suspects,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=503, detail=_safe_detail(e)) from e



"""Knowledge graph API — nodes, links, session graph data."""

from fastapi import Depends, HTTPException

from memory.db import get_connection, get_graph_data, get_node_links


def register_graph_routes(app, auth_dep):
    @app.get("/api/graph")
    async def get_graph(_=Depends(auth_dep)):
        links = await get_graph_data()

        db = await get_connection()
        try:
            cursor = await db.execute("SELECT id, name, created_at FROM sessions")
            sessions = await cursor.fetchall()
            cursor = await db.execute(
                "SELECT id, title, created_at FROM notes WHERE is_done=0 OR is_done IS NULL LIMIT 200"
            )
            notes = await cursor.fetchall()
        finally:
            await db.close()

        node_map = {}
        for s in sessions:
            nid = f"session_{s[0]}"
            node_map[nid] = {
                "id": nid,
                "type": "session",
                "label": s[1] or "Unnamed",
                "created_at": s[2],
                "connections": 0,
            }
        for n in notes:
            nid = f"note_{n[0]}"
            node_map[nid] = {
                "id": nid,
                "type": "note",
                "label": n[1] or "Untitled",
                "created_at": n[2],
                "connections": 0,
            }

        edges = []
        for link in links:
            src = f"{link['source_type']}_{link['source_id']}"
            tgt = f"{link['target_type']}_{link['target_id']}"
            if link["target_type"] == "topic" and tgt not in node_map:
                node_map[tgt] = {
                    "id": tgt,
                    "type": "topic",
                    "label": link["target_id"].replace("_", " "),
                    "created_at": None,
                    "connections": 0,
                }
            if link["source_type"] == "topic" and src not in node_map:
                node_map[src] = {
                    "id": src,
                    "type": "topic",
                    "label": link["source_id"].replace("_", " "),
                    "created_at": None,
                    "connections": 0,
                }
            if src in node_map:
                node_map[src]["connections"] += 1
            if tgt in node_map:
                node_map[tgt]["connections"] += 1
            if src in node_map or tgt in node_map:
                edges.append(
                    {
                        "source": src,
                        "target": tgt,
                        "type": link["link_type"],
                        "weight": link["weight"],
                    }
                )

        max_conn = max((n["connections"] for n in node_map.values()), default=1) or 1
        for node in node_map.values():
            node["size"] = max(1, round(1 + 9 * node["connections"] / max_conn))

        return {"nodes": list(node_map.values()), "edges": edges}

    @app.get("/api/graph/node/{node_type}/{node_id}")
    async def get_graph_node(node_type: str, node_id: str, _=Depends(auth_dep)):
        links = await get_node_links(node_type, node_id)

        db = await get_connection()
        try:
            if node_type == "session":
                cursor = await db.execute(
                    "SELECT id, name, created_at, last_active, message_count FROM sessions WHERE id=?",
                    (node_id,),
                )
                row = await cursor.fetchone()
                node = (
                    {
                        "id": row[0],
                        "name": row[1],
                        "created_at": row[2],
                        "last_active": row[3],
                        "message_count": row[4],
                    }
                    if row
                    else None
                )
            elif node_type == "note":
                try:
                    note_pk = int(node_id)
                except ValueError:
                    raise HTTPException(status_code=404, detail="Node not found")
                cursor = await db.execute(
                    "SELECT id, title, content, created_at FROM notes WHERE id=?",
                    (note_pk,),
                )
                row = await cursor.fetchone()
                node = (
                    {
                        "id": row[0],
                        "title": row[1],
                        "content": row[2],
                        "created_at": row[3],
                    }
                    if row
                    else None
                )
            elif node_type == "topic":
                node = {"id": node_id, "label": node_id.replace("_", " ")}
            else:
                node = None
        finally:
            await db.close()

        if node is None:
            raise HTTPException(status_code=404, detail="Node not found")

        return {"node": node, "links": links}


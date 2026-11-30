"""Graph model: nodes, edges and lookup indexes (schema v1)."""
from collections import defaultdict
from datetime import datetime, timezone

from . import VERSION

CONF_RANK = {"EXTRACTED": 3, "INFERRED": 2, "AMBIGUOUS": 1}
NODE_FIELDS = ("id", "kind", "subkind", "name", "qname", "file", "line_start", "line_end",
               "lang", "service", "layer", "community", "summary")


def make_node(**fields) -> dict:
    node = dict.fromkeys(NODE_FIELDS)
    node.update(fields)
    return node


class GraphIndex:
    def __init__(self):
        self.nodes = {}
        self.edges = {}  # (src, dst, type) -> edge dict
        self.by_name = defaultdict(set)   # lowercase simple name -> ids
        self.by_qname = defaultdict(set)
        self.by_file = defaultdict(set)
        self.by_kind = defaultdict(set)

    def _index(self, n, add=True):
        for idx, key in ((self.by_name, (n.get("name") or "").lower()), (self.by_qname, n.get("qname")),
                         (self.by_file, n.get("file")), (self.by_kind, n.get("kind"))):
            if key:
                (idx[key].add if add else idx[key].discard)(n["id"])

    def add_node(self, node: dict) -> str:
        node = make_node(**node)
        nid = node["id"]
        old = self.nodes.get(nid)
        if old is not None and old.get("file") and node.get("file") and old["file"] != node["file"]:
            nid = f"{nid}@{node['file']}"
            node["id"] = nid
            old = self.nodes.get(nid)
        if old is not None:
            self._index(old, add=False)
            for k, v in node.items():
                if v is not None:
                    old[k] = v
            self._index(old)
            return nid
        self.nodes[nid] = node
        self._index(node)
        return nid

    def add_edge(self, src, dst, type, confidence="EXTRACTED", evidence=None):
        key = (src, dst, type)
        old = self.edges.get(key)
        if old is None or CONF_RANK.get(confidence, 0) > CONF_RANK.get(old["confidence"], 0):
            self.edges[key] = {"src": src, "dst": dst, "type": type, "confidence": confidence, "evidence": evidence}

    def remove_file(self, rel: str):
        ids = set(self.by_file.get(rel, ()))
        for nid in ids:
            self._index(self.nodes.pop(nid), add=False)
        prefix = rel + ":"
        for key in [k for k, e in self.edges.items()
                    if k[0] in ids or k[1] in ids or (e["evidence"] or "").startswith(prefix)]:
            del self.edges[key]

    def to_json(self, stats: dict, communities=None) -> dict:
        edges = [e for k, e in sorted(self.edges.items()) if k[0] in self.nodes and k[1] in self.nodes]
        return {"schema_version": 1, "generator": f"codemap-build {VERSION}",
                "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "nodes": [self.nodes[k] for k in sorted(self.nodes)], "edges": edges,
                "communities": communities or [], "stats": stats}

    @classmethod
    def from_json(cls, graph: dict) -> "GraphIndex":
        index = cls()
        for n in graph.get("nodes", []):
            index.nodes[n["id"]] = make_node(**n)
            index._index(index.nodes[n["id"]])
        for e in graph.get("edges", []):
            index.edges[(e["src"], e["dst"], e["type"])] = dict(e)
        return index

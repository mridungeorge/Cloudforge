"""What changed between two versions of a design, in words."""

from cloudforge.ir.models import ArchitectureIR


def _fields(label: str, before: dict[str, object], after: dict[str, object]) -> list[str]:
    return [
        f"{label} {key}: {before.get(key)} -> {after.get(key)}"
        for key in after
        if before.get(key) != after.get(key)
    ]


def changes(before: ArchitectureIR, after: ArchitectureIR) -> list[str]:
    old = {n.id: n for n in before.nodes}
    new = {n.id: n for n in after.nodes}
    lines = [f"added {i} ({n.kind})" for i, n in new.items() if i not in old]
    lines += [f"removed {i} ({n.kind})" for i, n in old.items() if i not in new]
    lines += [f"changed {i}" for i, n in new.items() if i in old and old[i] != n]
    old_edges = {(e.from_, e.to): e for e in before.edges}
    new_edges = {(e.from_, e.to): e for e in after.edges}
    lines += [f"connected {a} to {b}" for a, b in new_edges if (a, b) not in old_edges]
    lines += [f"disconnected {a} from {b}" for a, b in old_edges if (a, b) not in new_edges]
    lines += [
        f"changed connection {a} to {b}"
        for (a, b), e in new_edges.items()
        if (a, b) in old_edges and old_edges[a, b] != e
    ]
    lines += _fields(
        "requirement",
        before.requirements.model_dump(mode="json"),
        after.requirements.model_dump(mode="json"),
    )
    lines += _fields(
        "placement",
        before.placement.model_dump(mode="json"),
        after.placement.model_dump(mode="json"),
    )
    seen = {d.id for d in before.decisions}
    lines += [f"decision: {d.topic}: {d.choice}" for d in after.decisions if d.id not in seen]
    return lines

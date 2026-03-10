"""
config_manager.py
=================
Project 11: JSON Config Manager
---------------------------------
Read, write, merge, validate, and diff JSON config files.
Pure stdlib — no external dependencies.

Features:
  - get / set / delete  : key-path access using dot notation (e.g. "db.host")
  - merge               : deep-merge two configs (with conflict strategy: left/right/ask)
  - diff                : show added / removed / changed keys between two configs
  - validate            : check required keys, types, and value constraints
  - flatten / unflatten : convert nested JSON ↔ flat dot-notation dict
  - env-override        : apply environment variables over a config
  - export              : write to .json or .env format

Usage:
    python src/config_manager.py get   app.json --key db.host
    python src/config_manager.py set   app.json --key db.port --value 5432
    python src/config_manager.py del   app.json --key debug
    python src/config_manager.py merge base.json override.json --out merged.json
    python src/config_manager.py diff  base.json new.json
    python src/config_manager.py flat  app.json
    python src/config_manager.py env   app.json          # apply env vars
    python src/config_manager.py export app.json --fmt dotenv
"""

import json
import os
import re
import sys
import copy
import argparse
from pathlib import Path
from datetime import datetime


# ─── LOAD / SAVE ─────────────────────────────────────────────────────────────

def load_json(filepath: str | Path) -> dict:
    """Load a JSON file and return as dict. Raises on invalid JSON."""
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"Config not found: {path}")
    with open(path, encoding="utf-8") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError(f"Invalid JSON in {path}: {e}")


def save_json(data: dict, filepath: str | Path, indent: int = 2) -> Path:
    """Write dict to a JSON file."""
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=indent, ensure_ascii=False)
    return path


# ─── KEY-PATH ACCESS (dot notation) ──────────────────────────────────────────

def _parse_key(key: str) -> list[str]:
    """Split "db.host" into ["db", "host"]. Supports array indices: "servers.0.port"."""
    return key.split(".")


def get_value(data: dict, key: str, default=None):
    """
    Get a value by dot-path key.
    e.g. get_value(cfg, "database.host") → "localhost"
    Returns default if key not found.
    """
    parts = _parse_key(key)
    node  = data
    for part in parts:
        if isinstance(node, dict):
            if part not in node:
                return default
            node = node[part]
        elif isinstance(node, list):
            try:
                node = node[int(part)]
            except (ValueError, IndexError):
                return default
        else:
            return default
    return node


def set_value(data: dict, key: str, value) -> dict:
    """
    Set a value by dot-path key, creating intermediate dicts as needed.
    Modifies in place and returns the data dict.
    """
    parts = _parse_key(key)
    node  = data
    for part in parts[:-1]:
        if part not in node or not isinstance(node[part], dict):
            node[part] = {}
        node = node[part]
    node[parts[-1]] = value
    return data


def delete_value(data: dict, key: str) -> tuple[dict, bool]:
    """
    Delete a key by dot-path. Returns (data, was_deleted).
    """
    parts = _parse_key(key)
    node  = data
    for part in parts[:-1]:
        if not isinstance(node, dict) or part not in node:
            return data, False
        node = node[part]
    if isinstance(node, dict) and parts[-1] in node:
        del node[parts[-1]]
        return data, True
    return data, False


# ─── FLATTEN / UNFLATTEN ─────────────────────────────────────────────────────

def flatten(data: dict, prefix: str = "", sep: str = ".") -> dict:
    """
    Flatten a nested dict to dot-notation keys.
    {"db": {"host": "localhost", "port": 5432}} → {"db.host": "localhost", "db.port": 5432}
    """
    result = {}
    for k, v in data.items():
        new_key = f"{prefix}{sep}{k}" if prefix else k
        if isinstance(v, dict) and v:
            result.update(flatten(v, new_key, sep))
        else:
            result[new_key] = v
    return result


def unflatten(flat: dict, sep: str = ".") -> dict:
    """Reverse of flatten — rebuild nested dict from dot-notation keys."""
    result = {}
    for key, value in flat.items():
        set_value(result, key, value)
    return result


# ─── DEEP MERGE ──────────────────────────────────────────────────────────────

def deep_merge(base: dict, override: dict, strategy: str = "right") -> tuple[dict, list[str]]:
    """
    Deep-merge override into base.

    strategy:
      "right"  — override wins on conflict (default)
      "left"   — base wins on conflict

    Returns (merged_dict, list_of_conflict_keys).
    """
    merged    = copy.deepcopy(base)
    conflicts = []

    def _merge(dst: dict, src: dict, path: str = ""):
        for k, v in src.items():
            full_key = f"{path}.{k}" if path else k
            if k in dst:
                if isinstance(dst[k], dict) and isinstance(v, dict):
                    _merge(dst[k], v, full_key)
                elif dst[k] != v:
                    conflicts.append(full_key)
                    if strategy == "right":
                        dst[k] = copy.deepcopy(v)
                    # else "left" — keep dst[k]
            else:
                dst[k] = copy.deepcopy(v)

    _merge(merged, override)
    return merged, conflicts


# ─── DIFF ────────────────────────────────────────────────────────────────────

def diff_configs(a: dict, b: dict) -> dict:
    """
    Compare two configs.
    Returns {"added": [...], "removed": [...], "changed": [...]}
    where each entry is a dot-path key.
    """
    flat_a = flatten(a)
    flat_b = flatten(b)

    keys_a = set(flat_a)
    keys_b = set(flat_b)

    added   = sorted(keys_b - keys_a)
    removed = sorted(keys_a - keys_b)
    changed = sorted(
        k for k in keys_a & keys_b
        if flat_a[k] != flat_b[k]
    )

    return {
        "added":   [{"key": k, "value": flat_b[k]} for k in added],
        "removed": [{"key": k, "old_value": flat_a[k]} for k in removed],
        "changed": [{"key": k, "from": flat_a[k], "to": flat_b[k]} for k in changed],
    }


# ─── VALIDATION ──────────────────────────────────────────────────────────────

VALID_TYPES = {
    "str": str, "string": str,
    "int": int, "integer": int,
    "float": float, "number": float,
    "bool": bool, "boolean": bool,
    "list": list, "array": list,
    "dict": dict, "object": dict,
}


def validate_config(data: dict, schema: dict) -> list[str]:
    """
    Validate config against a simple schema dict.

    Schema format:
    {
      "required": ["db.host", "app.port"],
      "types": {"db.port": "int", "app.debug": "bool"},
      "constraints": {"app.port": {"min": 1, "max": 65535}}
    }

    Returns list of error strings (empty = valid).
    """
    errors = []

    # Required keys
    for key in schema.get("required", []):
        val = get_value(data, key)
        if val is None:
            errors.append(f"Missing required key: '{key}'")

    # Type checks
    for key, type_name in schema.get("types", {}).items():
        val = get_value(data, key)
        if val is None:
            continue
        expected = VALID_TYPES.get(type_name)
        if expected and not isinstance(val, expected):
            errors.append(
                f"Type error '{key}': expected {type_name}, got {type(val).__name__}"
            )

    # Constraints
    for key, rules in schema.get("constraints", {}).items():
        val = get_value(data, key)
        if val is None:
            continue
        if "min" in rules and val < rules["min"]:
            errors.append(f"Constraint error '{key}': {val} < min {rules['min']}")
        if "max" in rules and val > rules["max"]:
            errors.append(f"Constraint error '{key}': {val} > max {rules['max']}")
        if "pattern" in rules:
            if not re.match(rules["pattern"], str(val)):
                errors.append(
                    f"Constraint error '{key}': '{val}' does not match pattern '{rules['pattern']}'"
                )
        if "allowed" in rules and val not in rules["allowed"]:
            errors.append(
                f"Constraint error '{key}': '{val}' not in allowed values {rules['allowed']}"
            )

    return errors


# ─── ENV OVERRIDE ─────────────────────────────────────────────────────────────

def apply_env_overrides(data: dict, prefix: str = "APP") -> tuple[dict, list[str]]:
    """
    Override config values with environment variables.
    Convention: APP__DB__HOST → db.host  (double underscore = dot separator)
    Returns (updated_data, list_of_applied_keys).
    """
    result  = copy.deepcopy(data)
    applied = []
    pat     = re.compile(rf"^{re.escape(prefix)}__(.+)$", re.IGNORECASE)

    for env_key, env_val in os.environ.items():
        m = pat.match(env_key)
        if m:
            dot_key = m.group(1).lower().replace("__", ".")
            # Attempt type coercion
            val: bool | int | float | str
            if env_val.lower() in ("true", "yes"):
                val = True
            elif env_val.lower() in ("false", "no"):
                val = False
            else:
                try:
                    val = int(env_val)
                except ValueError:
                    try:
                        val = float(env_val)
                    except ValueError:
                        val = env_val
            set_value(result, dot_key, val)
            applied.append(f"{env_key} → {dot_key} = {val!r}")

    return result, applied


# ─── EXPORT ──────────────────────────────────────────────────────────────────

def export_dotenv(data: dict) -> str:
    """Export config as .env format using flat dot-notation → UPPER_SNAKE_CASE."""
    lines = []
    flat  = flatten(data)
    for k, v in sorted(flat.items()):
        env_key = k.upper().replace(".", "_").replace("-", "_")
        if isinstance(v, str):
            lines.append(f'{env_key}="{v}"')
        elif isinstance(v, bool):
            lines.append(f"{env_key}={'true' if v else 'false'}")
        else:
            lines.append(f"{env_key}={v}")
    return "\n".join(lines)


# ─── DISPLAY HELPERS ──────────────────────────────────────────────────────────

def print_diff(diff: dict, a_name: str = "A", b_name: str = "B"):
    added   = diff["added"]
    removed = diff["removed"]
    changed = diff["changed"]

    print(f"\n  📊 Config Diff  |  {a_name}  →  {b_name}")
    print(f"  Added: {len(added)}  Removed: {len(removed)}  Changed: {len(changed)}\n")

    if added:
        print("  ++ ADDED")
        for item in added:
            print(f"     + {item['key']} = {item['value']!r}")

    if removed:
        print("\n  -- REMOVED")
        for item in removed:
            print(f"     - {item['key']} (was {item['old_value']!r})")

    if changed:
        print("\n  ~~ CHANGED")
        for item in changed:
            print(f"     ~ {item['key']}: {item['from']!r} → {item['to']!r}")

    if not (added or removed or changed):
        print("  ✓  Configs are identical.")
    print()


def print_flat(data: dict):
    flat = flatten(data)
    w    = max((len(k) for k in flat), default=10)
    print(f"\n  {'KEY':<{w}}  VALUE")
    print(f"  {'─'*w}  {'─'*30}")
    for k in sorted(flat):
        print(f"  {k:<{w}}  {flat[k]!r}")
    print()


# ─── CLI ─────────────────────────────────────────────────────────────────────

def _load_or_die(path: str) -> dict:
    try:
        return load_json(path)
    except (FileNotFoundError, ValueError) as e:
        print(f"  ✗  {e}")
        sys.exit(1)


def parse_args():
    p = argparse.ArgumentParser(description="JSON Config Manager")
    sub = p.add_subparsers(dest="command", required=True)

    # get
    g = sub.add_parser("get", help="Get a value by dot-path key.")
    g.add_argument("file"); g.add_argument("--key", required=True)
    g.add_argument("--default", default=None)

    # set
    s = sub.add_parser("set", help="Set a value by dot-path key.")
    s.add_argument("file"); s.add_argument("--key", required=True)
    s.add_argument("--value", required=True)
    s.add_argument("--type", choices=["str","int","float","bool"], default="str")

    # del
    d = sub.add_parser("del", help="Delete a key.")
    d.add_argument("file"); d.add_argument("--key", required=True)

    # merge
    m = sub.add_parser("merge", help="Deep-merge two configs.")
    m.add_argument("base"); m.add_argument("override")
    m.add_argument("--out", default=None)
    m.add_argument("--strategy", choices=["left","right"], default="right")

    # diff
    df = sub.add_parser("diff", help="Diff two configs.")
    df.add_argument("a"); df.add_argument("b")

    # flat
    fl = sub.add_parser("flat", help="Print config as flat dot-notation.")
    fl.add_argument("file")

    # env
    ev = sub.add_parser("env", help="Apply environment variable overrides.")
    ev.add_argument("file"); ev.add_argument("--prefix", default="APP")
    ev.add_argument("--out", default=None)

    # export
    ex = sub.add_parser("export", help="Export config to another format.")
    ex.add_argument("file"); ex.add_argument("--fmt", choices=["dotenv"], default="dotenv")
    ex.add_argument("--out", default=None)

    return p.parse_args()


def _coerce(value: str, type_name: str):
    if type_name == "int":   return int(value)
    if type_name == "float": return float(value)
    if type_name == "bool":  return value.lower() in ("true", "yes", "1")
    return value


def main():
    args = parse_args()

    if args.command == "get":
        data = _load_or_die(args.file)
        val  = get_value(data, args.key, args.default)
        print(json.dumps(val, indent=2, ensure_ascii=False) if isinstance(val, (dict, list)) else val)

    elif args.command == "set":
        data  = _load_or_die(args.file)
        val   = _coerce(args.value, args.type)
        data  = set_value(data, args.key, val)
        save_json(data, args.file)
        print(f"  ✓  {args.key} = {val!r}  →  saved to {args.file}")

    elif args.command == "del":
        data, deleted = delete_value(_load_or_die(args.file), args.key)
        if deleted:
            save_json(data, args.file)
            print(f"  ✓  Deleted '{args.key}' from {args.file}")
        else:
            print(f"  ✗  Key '{args.key}' not found.")

    elif args.command == "merge":
        base     = _load_or_die(args.base)
        override = _load_or_die(args.override)
        merged, conflicts = deep_merge(base, override, strategy=args.strategy)
        if conflicts:
            print(f"  ⚠️  Conflicts resolved ({args.strategy} wins): {', '.join(conflicts)}")
        out = Path(args.out) if args.out else Path(args.base).with_stem(
            Path(args.base).stem + "_merged"
        )
        save_json(merged, out)
        print(f"  ✓  Merged → {out}")

    elif args.command == "diff":
        a = _load_or_die(args.a)
        b = _load_or_die(args.b)
        print_diff(diff_configs(a, b), Path(args.a).name, Path(args.b).name)

    elif args.command == "flat":
        print_flat(_load_or_die(args.file))

    elif args.command == "env":
        data, applied = apply_env_overrides(_load_or_die(args.file), args.prefix)
        if applied:
            print("  Applied overrides:")
            for a in applied:
                print(f"    {a}")
        else:
            print(f"  ℹ️  No {args.prefix}__ env vars found.")
        if args.out:
            save_json(data, args.out)
            print(f"  ✓  Saved → {args.out}")

    elif args.command == "export":
        data = _load_or_die(args.file)
        if args.fmt == "dotenv":
            content = export_dotenv(data)
            if args.out:
                Path(args.out).write_text(content + "\n", encoding="utf-8")
                print(f"  ✓  Exported → {args.out}")
            else:
                print(content)


if __name__ == "__main__":
    main()

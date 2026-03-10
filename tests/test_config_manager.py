"""
test_config_manager.py — Project 11 unit tests (stdlib unittest)
Run: python -m unittest tests.test_config_manager -v
"""
import json
import os
import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.config_manager import (
    load_json, save_json,
    get_value, set_value, delete_value,
    flatten, unflatten,
    deep_merge, diff_configs,
    validate_config,
    apply_env_overrides,
    export_dotenv,
)


def tmp_json(data: dict) -> Path:
    f = tempfile.NamedTemporaryFile(suffix=".json", delete=False, mode="w", encoding="utf-8")
    json.dump(data, f)
    f.close()
    return Path(f.name)


BASE_CFG = {
    "app": {"name": "TestApp", "port": 8000, "debug": False},
    "database": {"host": "localhost", "port": 5432},
    "features": {"nlp": True},
}


# ─── LOAD / SAVE ─────────────────────────────────────────────────────────────

class TestLoadSave(unittest.TestCase):
    def test_load_valid(self):
        p = tmp_json({"key": "val"})
        d = load_json(p)
        self.assertEqual(d["key"], "val")

    def test_load_missing(self):
        with self.assertRaises(FileNotFoundError):
            load_json("/nonexistent/path.json")

    def test_load_invalid_json(self):
        f = tempfile.NamedTemporaryFile(suffix=".json", delete=False, mode="w")
        f.write("{bad json,,}")
        f.close()
        with self.assertRaises(ValueError):
            load_json(f.name)

    def test_save_and_reload(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "out.json"
            save_json({"x": 42}, p)
            self.assertEqual(load_json(p)["x"], 42)

    def test_save_creates_dirs(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "nested" / "dir" / "cfg.json"
            save_json({"a": 1}, p)
            self.assertTrue(p.exists())


# ─── GET VALUE ───────────────────────────────────────────────────────────────

class TestGetValue(unittest.TestCase):
    def test_top_level(self):      self.assertEqual(get_value(BASE_CFG, "features"), {"nlp": True})
    def test_nested(self):         self.assertEqual(get_value(BASE_CFG, "app.name"), "TestApp")
    def test_deep(self):           self.assertEqual(get_value(BASE_CFG, "database.port"), 5432)
    def test_missing_returns_default(self): self.assertIsNone(get_value(BASE_CFG, "x.y.z"))
    def test_custom_default(self): self.assertEqual(get_value(BASE_CFG, "nope", "fallback"), "fallback")
    def test_boolean_value(self):  self.assertFalse(get_value(BASE_CFG, "app.debug"))


# ─── SET VALUE ───────────────────────────────────────────────────────────────

class TestSetValue(unittest.TestCase):
    def test_set_existing(self):
        d = {"app": {"port": 8000}}
        set_value(d, "app.port", 9000)
        self.assertEqual(d["app"]["port"], 9000)

    def test_set_new_nested(self):
        d = {}
        set_value(d, "db.host", "localhost")
        self.assertEqual(d["db"]["host"], "localhost")

    def test_set_creates_intermediate(self):
        d = {}
        set_value(d, "a.b.c.d", 42)
        self.assertEqual(d["a"]["b"]["c"]["d"], 42)

    def test_set_top_level(self):
        d = {"x": 1}
        set_value(d, "x", 2)
        self.assertEqual(d["x"], 2)

    def test_set_returns_data(self):
        d = {}
        result = set_value(d, "k", "v")
        self.assertIs(result, d)


# ─── DELETE VALUE ────────────────────────────────────────────────────────────

class TestDeleteValue(unittest.TestCase):
    def test_delete_existing(self):
        d = {"a": {"b": 1, "c": 2}}
        _, deleted = delete_value(d, "a.b")
        self.assertTrue(deleted)
        self.assertNotIn("b", d["a"])

    def test_delete_missing(self):
        d = {"a": 1}
        _, deleted = delete_value(d, "x.y")
        self.assertFalse(deleted)

    def test_delete_top_level(self):
        d = {"x": 1, "y": 2}
        _, deleted = delete_value(d, "x")
        self.assertTrue(deleted)
        self.assertNotIn("x", d)


# ─── FLATTEN / UNFLATTEN ─────────────────────────────────────────────────────

class TestFlattenUnflatten(unittest.TestCase):
    def test_flatten_basic(self):
        f = flatten({"a": {"b": 1}})
        self.assertEqual(f, {"a.b": 1})

    def test_flatten_deep(self):
        f = flatten({"x": {"y": {"z": 42}}})
        self.assertIn("x.y.z", f)
        self.assertEqual(f["x.y.z"], 42)

    def test_flatten_preserves_scalars(self):
        f = flatten({"k": "v"})
        self.assertEqual(f["k"], "v")

    def test_flatten_empty_dict_not_descended(self):
        f = flatten({"a": {}})
        self.assertEqual(f["a"], {})

    def test_unflatten_reverses_flatten(self):
        original = {"app": {"name": "X", "port": 8000}, "db": {"host": "localhost"}}
        self.assertEqual(unflatten(flatten(original)), original)

    def test_unflatten_basic(self):
        d = unflatten({"a.b": 1, "a.c": 2})
        self.assertEqual(d["a"]["b"], 1)
        self.assertEqual(d["a"]["c"], 2)


# ─── DEEP MERGE ──────────────────────────────────────────────────────────────

class TestDeepMerge(unittest.TestCase):
    def test_right_wins_on_conflict(self):
        base     = {"a": 1}
        override = {"a": 2}
        merged, _ = deep_merge(base, override, "right")
        self.assertEqual(merged["a"], 2)

    def test_left_wins_on_conflict(self):
        base     = {"a": 1}
        override = {"a": 2}
        merged, _ = deep_merge(base, override, "left")
        self.assertEqual(merged["a"], 1)

    def test_new_keys_added(self):
        merged, _ = deep_merge({"a": 1}, {"b": 2})
        self.assertIn("a", merged)
        self.assertIn("b", merged)

    def test_nested_merge(self):
        base     = {"db": {"host": "local", "port": 5432}}
        override = {"db": {"host": "remote"}}
        merged, _ = deep_merge(base, override)
        self.assertEqual(merged["db"]["host"], "remote")
        self.assertEqual(merged["db"]["port"], 5432)   # preserved

    def test_conflict_keys_reported(self):
        base     = {"x": 1, "y": 2}
        override = {"x": 9}
        _, conflicts = deep_merge(base, override)
        self.assertIn("x", conflicts)

    def test_original_not_mutated(self):
        base     = {"a": {"b": 1}}
        override = {"a": {"b": 2}}
        deep_merge(base, override)
        self.assertEqual(base["a"]["b"], 1)


# ─── DIFF ────────────────────────────────────────────────────────────────────

class TestDiffConfigs(unittest.TestCase):
    def setUp(self):
        self.a = {"x": 1, "y": {"z": "old"}, "keep": True}
        self.b = {"x": 2, "y": {"z": "new"}, "added": 99}

    def test_changed_detected(self):
        d = diff_configs(self.a, self.b)
        keys = [c["key"] for c in d["changed"]]
        self.assertIn("x", keys)
        self.assertIn("y.z", keys)

    def test_added_detected(self):
        d = diff_configs(self.a, self.b)
        keys = [c["key"] for c in d["added"]]
        self.assertIn("added", keys)

    def test_removed_detected(self):
        d = diff_configs(self.a, self.b)
        keys = [c["key"] for c in d["removed"]]
        self.assertIn("keep", keys)

    def test_identical_configs(self):
        d = diff_configs({"a": 1}, {"a": 1})
        self.assertEqual(d["added"], [])
        self.assertEqual(d["removed"], [])
        self.assertEqual(d["changed"], [])

    def test_changed_from_to_values(self):
        d = diff_configs({"k": "old"}, {"k": "new"})
        ch = d["changed"][0]
        self.assertEqual(ch["from"], "old")
        self.assertEqual(ch["to"],   "new")


# ─── VALIDATE ────────────────────────────────────────────────────────────────

class TestValidateConfig(unittest.TestCase):
    def setUp(self):
        self.data = {"app": {"port": 8080, "debug": True}, "db": {"host": "localhost"}}
        self.schema = {
            "required": ["app.port", "db.host"],
            "types": {"app.port": "int", "app.debug": "bool"},
            "constraints": {"app.port": {"min": 1024, "max": 65535}},
        }

    def test_valid_config(self):
        errors = validate_config(self.data, self.schema)
        self.assertEqual(errors, [])

    def test_missing_required(self):
        errors = validate_config({}, self.schema)
        self.assertTrue(any("app.port" in e for e in errors))

    def test_wrong_type(self):
        d = {"app": {"port": "not_an_int"}}
        errors = validate_config(d, {"types": {"app.port": "int"}})
        self.assertTrue(any("Type error" in e for e in errors))

    def test_constraint_min(self):
        d = {"app": {"port": 80}}
        errors = validate_config(d, {"constraints": {"app.port": {"min": 1024}}})
        self.assertTrue(any("min" in e for e in errors))

    def test_constraint_max(self):
        d = {"app": {"port": 99999}}
        errors = validate_config(d, {"constraints": {"app.port": {"max": 65535}}})
        self.assertTrue(any("max" in e for e in errors))

    def test_constraint_allowed(self):
        d = {"log": {"level": "VERBOSE"}}
        errors = validate_config(d, {"constraints": {"log.level": {"allowed": ["DEBUG","INFO"]}}})
        self.assertTrue(any("allowed" in e for e in errors))

    def test_constraint_pattern(self):
        d = {"app": {"version": "bad-version"}}
        errors = validate_config(d, {"constraints": {"app.version": {"pattern": r"^\d+\.\d+\.\d+$"}}})
        self.assertTrue(any("pattern" in e for e in errors))


# ─── ENV OVERRIDE ─────────────────────────────────────────────────────────────

class TestEnvOverride(unittest.TestCase):
    def test_applies_string(self):
        os.environ["APP__DB__HOST"] = "prod-db"
        data, applied = apply_env_overrides({"db": {"host": "local"}}, prefix="APP")
        del os.environ["APP__DB__HOST"]
        self.assertEqual(data["db"]["host"], "prod-db")
        self.assertTrue(len(applied) > 0)

    def test_coerces_int(self):
        os.environ["APP__APP__PORT"] = "9999"
        data, _ = apply_env_overrides({}, prefix="APP")
        del os.environ["APP__APP__PORT"]
        self.assertEqual(data["app"]["port"], 9999)

    def test_coerces_bool(self):
        os.environ["APP__DEBUG"] = "true"
        data, _ = apply_env_overrides({}, prefix="APP")
        del os.environ["APP__DEBUG"]
        self.assertIs(data["debug"], True)

    def test_no_matching_vars(self):
        _, applied = apply_env_overrides({}, prefix="ZZZNOMATCH")
        self.assertEqual(applied, [])


# ─── EXPORT DOTENV ───────────────────────────────────────────────────────────

class TestExportDotenv(unittest.TestCase):
    def test_basic_export(self):
        out = export_dotenv({"app": {"name": "X", "port": 8000}})
        self.assertIn("APP_NAME", out)
        self.assertIn("APP_PORT=8000", out)

    def test_bool_lowercase(self):
        out = export_dotenv({"debug": True})
        self.assertIn("DEBUG=true", out)

    def test_string_quoted(self):
        out = export_dotenv({"host": "localhost"})
        self.assertIn('"localhost"', out)


if __name__ == "__main__":
    unittest.main(verbosity=2)

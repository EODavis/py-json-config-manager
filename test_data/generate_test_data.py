"""
generate_test_data.py — creates sample JSON config files for testing
Run: python test_data/generate_test_data.py
"""
import json
from pathlib import Path

BASE = Path(__file__).parent


def write(name, data):
    p = BASE / name
    p.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"  ✓  {name}")


def main():
    write("app_base.json", {
        "app": {"name": "DSN Platform", "version": "1.0.0", "debug": False, "port": 8000},
        "database": {"host": "localhost", "port": 5432, "name": "dsn_db", "pool_size": 10},
        "logging": {"level": "INFO", "file": "logs/app.log", "rotate": True},
        "features": {"nlp": True, "audio_validation": False, "grants_tracker": True},
    })

    write("app_override.json", {
        "app": {"debug": True, "port": 9000, "environment": "staging"},
        "database": {"host": "staging-db.internal", "pool_size": 20},
        "logging": {"level": "DEBUG"},
        "cache": {"enabled": True, "ttl_seconds": 300},
    })

    write("schema.json", {
        "required": ["app.name", "database.host", "database.port"],
        "types": {
            "app.port":      "int",
            "app.debug":     "bool",
            "database.port": "int",
            "database.pool_size": "int",
        },
        "constraints": {
            "app.port":      {"min": 1024, "max": 65535},
            "database.port": {"min": 1,    "max": 65535},
            "logging.level": {"allowed": ["DEBUG", "INFO", "WARNING", "ERROR"]},
        },
    })

    print(f"\n  🎉 Test configs generated.\n")


if __name__ == "__main__":
    main()

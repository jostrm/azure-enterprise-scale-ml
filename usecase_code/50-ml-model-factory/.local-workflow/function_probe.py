"""Invoke the storage Function's existing health handler, not a local imitation server."""
import argparse
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.workspace))
    import azure.functions as functions
    from function_app import health_check
    request = functions.HttpRequest(method="GET", url="http://127.0.0.1/api/health", body=b"")
    response = health_check.build().get_user_function()(request)
    if response.status_code != 200:
        raise RuntimeError(f"Existing health handler returned HTTP {response.status_code}")
    print(response.get_body().decode("utf-8"))
    print("In-process health handler only; Core Tools, storage credentials and networking are NOT verified.")


if __name__ == "__main__":
    main()

import json
import argparse

def merge_json(existing, new_weather, policy):
    if policy == "skip_if_exists" and "weather" in existing:
        return existing

    if policy == "overwrite":
        existing["weather"] = new_weather

    elif policy == "append":
        if isinstance(existing.get("weather"), list):
            existing["weather"].append(new_weather)
        elif "weather" in existing:
            existing["weather"] = [existing["weather"], new_weather]
        else:
            existing["weather"] = [new_weather]
    return existing

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--existing-json", required=True)
    parser.add_argument("--new-weather", required=True)
    parser.add_argument("--merge-policy", choices=["append", "overwrite", "skip_if_exists"], default="append")
    args = parser.parse_args()

    with open(args.existing_json, 'r') as f:
        data = json.load(f)
    with open(args.new_weather, 'r') as f:
        new = json.load(f)

    result = merge_json(data, new, args.merge_policy)
    print(json.dumps(result, indent=2))


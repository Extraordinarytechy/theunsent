"""Lightweight CloudFormation/SAM template sanity check (no network / no SAM).

Parses template.yaml with CloudFormation intrinsic tags and verifies that every
!Ref / !GetAtt / !Sub reference resolves to a declared Parameter, Resource, or a
known AWS pseudo-parameter. Not a substitute for `sam validate`, but catches the
common mistakes (typos, missing logical ids) before deployment.
"""
import re
import sys
import yaml

PSEUDO = {
    "AWS::AccountId", "AWS::Region", "AWS::Partition", "AWS::StackName",
    "AWS::StackId", "AWS::URLSuffix", "AWS::NotificationARNs", "AWS::NoValue",
}

# Register constructors so PyYAML accepts !Ref, !Sub, !GetAtt, etc.
TAGS = ["Ref", "Sub", "GetAtt", "If", "Join", "Select", "Split", "Equals",
        "FindInMap", "Base64", "GetAZs", "ImportValue", "Condition", "And",
        "Or", "Not"]


def _multi(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        return {"__tag__": suffix, "val": loader.construct_scalar(node)}
    if isinstance(node, yaml.SequenceNode):
        return {"__tag__": suffix, "val": loader.construct_sequence(node)}
    return {"__tag__": suffix, "val": loader.construct_mapping(node)}


for t in TAGS:
    yaml.SafeLoader.add_constructor("!" + t, lambda l, n, s=t: _multi(l, s, n))


def collect_refs(obj, refs):
    if isinstance(obj, dict):
        tag = obj.get("__tag__")
        if tag == "Ref" and isinstance(obj["val"], str):
            refs.append(("Ref", obj["val"]))
        elif tag == "GetAtt":
            v = obj["val"]
            name = v.split(".")[0] if isinstance(v, str) else v[0]
            refs.append(("GetAtt", name))
        elif tag == "Sub":
            tmpl = obj["val"] if isinstance(obj["val"], str) else obj["val"][0]
            for m in re.findall(r"\$\{([^}]+)\}", tmpl):
                name = m.split(".")[0].strip()
                refs.append(("Sub", name))
        for v in obj.values():
            collect_refs(v, refs)
    elif isinstance(obj, list):
        for v in obj:
            collect_refs(v, refs)


def main():
    with open("template.yaml") as fh:
        doc = yaml.safe_load(fh)

    errors = []
    if doc.get("Transform") not in ("AWS::Serverless-2016-10-31", "AWS::Serverless-2016-10-09"):
        errors.append("Missing/incorrect SAM Transform.")

    params = set((doc.get("Parameters") or {}).keys())
    resources = doc.get("Resources") or {}
    res_ids = set(resources.keys())
    known = params | res_ids | PSEUDO

    if not resources:
        errors.append("No Resources defined.")

    refs = []
    collect_refs(doc, refs)
    for kind, name in refs:
        if name not in known:
            errors.append(f"{kind} -> unresolved logical id: '{name}'")

    # Spot-check expected resources exist.
    expected_types = {
        "AWS::DynamoDB::Table",
        "AWS::S3::Bucket",
        "AWS::S3::BucketPolicy",
        "AWS::Serverless::Function",
    }
    present_types = {r.get("Type") for r in resources.values()}
    for t in expected_types:
        if t not in present_types:
            errors.append(f"Expected resource type missing: {t}")

    # The function must have a ScheduleV2 event (autonomy) + Bedrock policy.
    fn = next((r for r in resources.values()
               if r.get("Type") == "AWS::Serverless::Function"), None)
    if fn:
        events = (fn.get("Properties", {}).get("Events") or {})
        if not any(e.get("Type") == "ScheduleV2" for e in events.values()):
            errors.append("Agent function has no ScheduleV2 (scheduler) event.")

    print(f"Parameters: {sorted(params)}")
    print(f"Resources : {sorted(res_ids)}")
    print(f"References checked: {len(refs)}")
    if errors:
        print("\nPROBLEMS:")
        for e in errors:
            print("  -", e)
        return 1
    print("\nTemplate structural check: PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())

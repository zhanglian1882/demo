"""本体加载与版本兼容校验（设计文档 Task 3 Step 1）。"""

from __future__ import annotations

import copy

from compliance_quality.ontology import (
    check_compatibility,
    load_pack_ontology,
    parse_ontology,
)


def _base_definition() -> dict:
    return {
        "ontologyVersion": "1.0.0",
        "domainPack": "audit",
        "entityTypes": [
            {
                "name": "Bid",
                "businessKey": "bidNo",
                "properties": [
                    {"name": "bidNo", "dataType": "STRING", "required": True},
                    {"name": "bidAmount", "dataType": "AMOUNT", "required": True},
                    {"name": "remark", "dataType": "STRING", "required": False},
                ],
            }
        ],
        "relationTypes": [
            {"name": "BIDS_FOR", "source": "Bid", "target": "Tender"}
        ],
        "constraints": [],
    }


def test_pack_ontology_parses_project_and_document_profiles():
    ontology = load_pack_ontology("audit")
    assert ontology.domain_pack == "audit"
    assert ontology.version == "0.2.0"
    assert ontology.entity_type("Bid") is not None
    assert ontology.entity_type("Bid").business_key == "bidNo"
    bid = ontology.entity_type("Bid")
    assert bid.property("bidAmount").data_type == "AMOUNT"
    assert bid.property("bidderName").required is True
    assert ontology.relation_type("BIDS_FOR").cardinality == "MANY_TO_ONE"
    assert ontology.relation_type("CITES_REGULATION").target_type == "REGULATION"
    assert ontology.entity_type("REGULATION").profile == "document"
    assert ontology.checksum


def test_added_optional_property_is_compatible():
    old = parse_ontology(_base_definition())
    data = copy.deepcopy(_base_definition())
    data["ontologyVersion"] = "1.1.0"
    data["entityTypes"][0]["properties"].append(
        {"name": "bondAmount", "dataType": "AMOUNT", "required": False}
    )
    new = parse_ontology(data)
    result = check_compatibility(new, old)
    assert result["compatible"] is True
    assert result["breaking"] == []
    assert "property:Bid.bondAmount" in result["added"]


def test_removed_property_is_rejected():
    old = parse_ontology(_base_definition())
    data = copy.deepcopy(_base_definition())
    data["ontologyVersion"] = "1.1.0"
    data["entityTypes"][0]["properties"] = [
        item for item in data["entityTypes"][0]["properties"] if item["name"] != "remark"
    ]
    new = parse_ontology(data)
    result = check_compatibility(new, old)
    assert result["compatible"] is False
    assert any(item["code"] == "PROPERTY_REMOVED" for item in result["breaking"])


def test_changed_property_type_is_rejected():
    old = parse_ontology(_base_definition())
    data = copy.deepcopy(_base_definition())
    data["ontologyVersion"] = "1.1.0"
    data["entityTypes"][0]["properties"][1]["dataType"] = "STRING"
    new = parse_ontology(data)
    result = check_compatibility(new, old)
    assert result["compatible"] is False
    assert any(item["code"] == "PROPERTY_TYPE_CHANGED" for item in result["breaking"])


def test_new_required_property_is_rejected():
    old = parse_ontology(_base_definition())
    data = copy.deepcopy(_base_definition())
    data["ontologyVersion"] = "1.1.0"
    data["entityTypes"][0]["properties"].append(
        {"name": "tenderNo", "dataType": "STRING", "required": True}
    )
    new = parse_ontology(data)
    result = check_compatibility(new, old)
    assert result["compatible"] is False
    assert any(item["code"] == "PROPERTY_ADDED_REQUIRED" for item in result["breaking"])


def test_removed_entity_or_relation_is_rejected():
    old = parse_ontology(_base_definition())
    data = copy.deepcopy(_base_definition())
    data["ontologyVersion"] = "1.1.0"
    data["entityTypes"] = []
    data["relationTypes"] = []
    new = parse_ontology(data)
    result = check_compatibility(new, old)
    codes = {item["code"] for item in result["breaking"]}
    assert result["compatible"] is False
    assert {"ENTITY_TYPE_REMOVED", "RELATION_TYPE_REMOVED"} <= codes

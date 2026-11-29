import base64
import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from PIL import Image

from app.findings import FindingStore, content_hash, from_display_audit
from app.workbench_api import Workbench, create_workbench
from test_findings import display_result


class VisualEvidenceTests(unittest.TestCase):
    def test_local_inspection_validates_regions_and_keeps_original_source(self):
        from app.visual_evidence import inspect_image, render_region

        buffer = io.BytesIO()
        Image.new("RGB", (200, 100), "navy").save(buffer, format="PNG")
        body = buffer.getvalue()
        payload = {"observations": [{"category": "instrument", "detail": "左右两处圆形仪表图形",
                                     "box": {"left": 100, "top": 200, "width": 700, "height": 500}}]}
        with TemporaryDirectory() as directory:
            source = Path(directory) / "raw-image"
            source.write_bytes(body)
            with patch("app.visual_evidence.httpx.Client") as client:
                response = httpx.Response(200, json={"message": {"content": json.dumps(payload)}},
                                          request=httpx.Request("POST", "http://127.0.0.1:11434/api/chat"))
                post = client.return_value.__enter__.return_value.post
                post.return_value = response
                result = inspect_image(source, content_hash(body), surface="instrument", model="test-local")
                self.assertEqual(result["status"], "观察待复核")
                self.assertEqual(result["observations"][0]["box"], [100, 200, 800, 700])
                sent = post.call_args.kwargs["json"]["messages"][-1]["images"][0]
                self.assertGreater(len(base64.b64decode(sent)), 0)
                region = render_region(body, result["observations"][0]["box"])
                with Image.open(io.BytesIO(region)) as cropped:
                    self.assertEqual(cropped.size, (140, 50))
                self.assertEqual(source.read_bytes(), body)

                payload["observations"][0]["box"] = {"left": 900, "top": 0, "width": 220, "height": 100}
                post.return_value = httpx.Response(200, json={"message": {"content": json.dumps(payload)}},
                                                   request=response.request)
                invalid = inspect_image(source, content_hash(body), surface="instrument", model="test-local")
                self.assertEqual(invalid["status"], "未读到清晰观察")
                self.assertEqual(invalid["observations"], [])

    def test_image_model_observations_never_fill_numeric_claims_or_new_source_group(self):
        record = display_result()
        photo = record["evidence"][2]
        photo["visual"] = {"model": "test-local", "status": "观察待复核", "observations": [
            {"category": "instrument", "detail": "疑似可见 13 英寸显示", "box": [0, 0, 500, 500]},
        ]}
        finding = from_display_audit("visual", record)
        self.assertEqual(len(finding.visual_analysis), 1)
        self.assertEqual(finding.visual_analysis[0].evidence_id, finding.evidence[2].id)
        self.assertEqual(len(finding.evidence), 4)
        self.assertTrue(all(str(claim.value) != "13" for claim in finding.claims))

    def test_crop_endpoint_uses_the_original_digest_and_stored_region(self):
        buffer = io.BytesIO()
        Image.new("RGB", (200, 100), "navy").save(buffer, format="JPEG")
        body = buffer.getvalue()
        raw = display_result()
        raw["evidence"][2]["sha256"] = content_hash(body)
        raw["evidence"][2]["visual"] = {"model": "test-local", "status": "观察待复核", "observations": [
            {"category": "instrument", "detail": "可复核的区域", "box": [200, 100, 600, 700]},
        ]}
        with TemporaryDirectory() as directory:
            root = Path(directory)
            store = FindingStore(root / "findings.sqlite")
            finding = store.save(from_display_audit("visual-region", raw))
            asset = root / raw["evidence"][2]["sha256"]
            asset.write_bytes(body)
            jobs = Workbench(root / "jobs.sqlite", findings=store, assets=root)
            with TestClient(create_workbench(jobs)) as client:
                path = f"/api/findings/{finding.id}/1/image/{finding.visual_analysis[0].evidence_id}/region"
                result = client.get(path + "/0")
                self.assertEqual(result.status_code, 200)
                with Image.open(io.BytesIO(result.content)) as crop:
                    self.assertEqual(crop.size, (80, 60))
                self.assertEqual(client.get(path + "/1").status_code, 404)
                asset.write_bytes(b"wrong original")
                self.assertEqual(client.get(path + "/0").status_code, 409)

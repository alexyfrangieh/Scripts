"""Simple requests-based client for the Harvester FastAPI backend."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from urllib.parse import urlencode

import requests


def _env(key: str, default: str) -> str:
    value = os.getenv(key, default)
    return value.rstrip("/")


API_BASE = _env("HARVESTER_API_BASE", "http://127.0.0.1:8000")


@dataclass
class HarvesterClient:
    api_base: str = API_BASE
    timeout: int = 30

    def _get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        url = f"{self.api_base}{path}"
        response = requests.get(url, params=params, timeout=self.timeout)
        response.raise_for_status()
        return response.json()

    def build_query_url(self, project_id: str, params: Optional[Dict[str, Any]] = None) -> str:
        query = urlencode(params or {})
        base = f"{self.api_base}/api/v1/projects/{project_id}/images"
        return f"{base}?{query}" if query else base

    def list_projects(self) -> List[Dict[str, Any]]:
        payload = self._get("/api/v1/projects")
        return payload.get("projects", [])

    def query_images(
        self,
        project_id: str,
        *,
        iso_min: Optional[int] = None,
        iso_max: Optional[int] = None,
        light_value: float,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        temperature_min: Optional[float] = None,
        temperature_max: Optional[float] = None,
        limit: int = 1000,
        offset: int = 0,
        format: str = "json",
    ) -> Dict[str, Any]:
        params: Dict[str, Any] = {
            "limit": limit,
            "offset": offset,
            "format": format,
        }
        params["light_value"] = light_value
        if iso_min is not None:
            params["iso_min"] = iso_min
        if iso_max is not None:
            params["iso_max"] = iso_max
        if date_from:
            params["date_from"] = date_from
        if date_to:
            params["date_to"] = date_to
        if temperature_min is not None:
            params["temperature_min"] = temperature_min
        if temperature_max is not None:
            params["temperature_max"] = temperature_max

        payload = self._get(f"/api/v1/projects/{project_id}/images", params=params)
        return payload

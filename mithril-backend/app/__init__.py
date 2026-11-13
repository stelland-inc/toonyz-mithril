"""Mithril Backend - Async job orchestrator for video generation."""

import os

# Every structured Gemini call sends JSON mode (response_mime_type / response_schema). The
# requirement is unpinned (google-genai>=1.0.0) and google-genai 3.x defaults the Gemini API to
# `v1`, which has no JSON mode, so a fresh image fails every structured call with
# "JSON mode is not enabled for api version v1". "beta" is the SDK's own alias: v1beta for the
# Gemini API and v1beta1 for Vertex. Set before any module creates a genai.Client; an explicit
# value in the environment still wins.
os.environ.setdefault("GOOGLE_GENAI_API_VERSION", "beta")

"""No credentials, network, MCP package or model calls required."""
import asyncio
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1] / "scripts"))

from tavily_mcp_bridge import SearchTools, choose_search, unpack, review_sources


class Tests(unittest.TestCase):
    def test_wrong_dataset_removed_official_first(self):
        source = {"answer": "Unverified summary about another dataset", "results": [
            {"title": "Online Retail II", "url": "https://github.com/example/online-retail-ii/README.md", "content": "2009 to 2011"},
            {"title": "Online Retail mirror", "url": "https://example.org/retail", "content": "A secondary source"},
            {"title": "Online Retail", "url": "https://archive.ics.uci.edu/dataset/352/online+retail", "content": "2010 to 2011"},
            {"url": "https://archive.ics.uci.edu/datasets", "title": "Catalog"},
            {"url": "https://archive.ics.uci.edu/dataset/502/anything", "title": "Other data"}]}
        value, review = review_sources(source, "UCI Online Retail dataset coverage dates")
        self.assertEqual(review["kept"], 2)
        self.assertEqual(review["excluded_counts"]["different_dataset"], 2)
        self.assertTrue(review["official_source_found"])
        self.assertEqual(value["results"][0]["source_priority"], "official_dataset_page")
        self.assertNotIn("answer", value)

    def test_no_official_source_does_not_fake_verification(self):
        value, review = review_sources({"results": [{"url": "https://archive.ics.uci.edu.evil.example/dataset/352/online+retail", "content": "Online Retail"}]}, "Online Retail source")
        self.assertFalse(review["official_source_found"])
        self.assertEqual(value["results"][0]["source_priority"], "secondary_unverified")

    def test_explicit_other_dataset_and_general_queries_unchanged(self):
        source = {"results": [{"title": "Online Retail II", "url": "https://example.org/ii"}]}
        for query in ["Online Retail II source", "Germany ecommerce trends"]:
            value, review = review_sources(source, query)
            self.assertIs(value, source)
            self.assertFalse(review["applied"])

    def test_unknown_structure_and_empty_results(self):
        for source in ["unstructured text", {"answer": "unknown"}, {"results": []}]:
            value, review = review_sources(source, "Online Retail UCI")
            self.assertEqual(value["results"], [])
            self.assertTrue(review["applied"])

    def test_invalid_urls_and_duplicates(self):
        page = {"url": "https://archive.ics.uci.edu/dataset/352/online+retail", "content": "Online Retail"}
        source = {"results": [page, page, {"url": "javascript:alert(1)"}, {"url": None}]}
        value, review = review_sources(source, "Online Retail dataset")
        self.assertEqual(len(value["results"]), 1)
        self.assertEqual(review["excluded_counts"], {"duplicate": 1, "invalid_url": 2})

    def test_discovery(self):
        tool = NS(name="tavily-search")
        self.assertIs(choose_search([NS(name="crawl"), tool]), tool)
        with self.assertRaises(ValueError):
            choose_search([NS(name="crawl")])

    def test_unpack_redacts_and_truncates(self):
        value = unpack(NS(is_error=False, structured_content={"text": "secret-key" + "x" * 30000}), "secret-key")
        self.assertNotIn("secret-key", value["data"])
        self.assertTrue(value["content_truncated"])
        self.assertEqual(len(value["data"]), 20000)

    def test_error_and_text(self):
        self.assertFalse(unpack(NS(is_error=True))["ok"])
        value = unpack(NS(is_error=False, structured_content=None,
                          content=[NS(type="text", text='{"url":"https://example.org"}')]))
        self.assertIn("example.org", value["data"])

    def test_arguments_and_time_budget(self):
        tools = SearchTools(None, None, None, "test")
        for bad in ({}, {"query": ""}, {"query": "x" * 501}, {"query": "x", "secret": "y"}):
            with self.assertRaises(ValueError):
                tools.call("web_search", bad)
        tools.deadline = time.monotonic() - 1
        with self.assertRaises(ValueError):
            tools.call("web_search", {"query": "public"})
        self.assertEqual(tools.search_count, 0)
        self.assertTrue(tools.call("describe_sales", {})["ok"])

    def test_async_bridge_and_cap(self):
        async def exercise():
            calls = []
            class FakeClient:
                async def call_tool(self, name, arguments):
                    calls.append((name, arguments))
                    return NS(is_error=False, structured_content={"results": [{"url": "https://example.org"}]})
            remote = NS(name="tavily_search", input_schema={"properties": {"query": {}, "max_results": {}}})
            tools = SearchTools(FakeClient(), remote, asyncio.get_running_loop(), "secret-key")
            result = await asyncio.to_thread(tools.call, "web_search", {"query": "Online Retail UCI"})
            self.assertTrue(result["ok"])
            await asyncio.to_thread(tools.call, "web_search", {"query": "Online Retail dates"})
            with self.assertRaises(ValueError):
                await asyncio.to_thread(tools.call, "web_search", {"query": "third search"})
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0][1], {"query": "Online Retail UCI", "max_results": 5})
        asyncio.run(exercise())

    def test_remote_failure_is_not_success(self):
        async def exercise():
            class BrokenClient:
                async def call_tool(self, *args):
                    raise RuntimeError("secret-key")
            tools = SearchTools(BrokenClient(), NS(name="tavily_search", input_schema={}), asyncio.get_running_loop(), "secret-key")
            result = await asyncio.to_thread(tools.call, "web_search", {"query": "public"})
            self.assertFalse(result["ok"])
            self.assertNotIn("secret-key", str(result))
        asyncio.run(exercise())


if __name__ == "__main__":
    unittest.main(verbosity=2)

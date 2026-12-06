"""Offline MCP search/read tests; never calls a real model or website."""
import asyncio
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from tavily_mcp_bridge import SearchTools, public_url
from web_agent_service import AgentService

URL = 'https://archive.ics.uci.edu/dataset/352/online+retail'
SEARCH = NS(name='tavily_search', input_schema={'properties': {'query': {}, 'max_results': {}}})
EXTRACT = NS(name='tavily_extract', input_schema={'properties': {'urls': {}, 'extract_depth': {}}})


class FakeClient:
    def __init__(self, mode='good'):
        self.mode, self.calls = mode, []

    async def list_tools(self, cursor=None):
        return NS(tools=[SEARCH] if self.mode == 'missing' else [SEARCH, EXTRACT], next_cursor=None)

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        if name == 'tavily_search':
            return NS(is_error=False, structured_content={'results': [
                {'url': 'https://example.org/online-retail-ii', 'title': 'Online Retail II'},
                {'url': URL, 'title': 'Online Retail', 'content': 'Coverage dates'}]})
        if self.mode == 'error':
            return NS(is_error=True)
        content = '' if self.mode == 'empty' else 'Original page text with dummy-secret'
        url = 'https://example.org/other' if self.mode == 'mismatch' else URL
        return NS(is_error=False, structured_content={'results': [{'url': url, 'raw_content': content}]})


class Tests(unittest.IsolatedAsyncioTestCase):
    async def setup_tools(self, mode='good'):
        client = FakeClient(mode)
        tools = SearchTools(client, SEARCH, asyncio.get_running_loop(), 'dummy-secret')
        await asyncio.to_thread(tools.call, 'web_search', {'query': 'UCI Online Retail source'})
        return client, tools

    async def test_search_read_and_budget(self):
        client, tools = await self.setup_tools()
        result = await asyncio.to_thread(tools.call, 'read_webpage', {'url': URL})
        self.assertTrue(result['ok'])
        self.assertNotIn('dummy-secret', result['content'])
        self.assertEqual(client.calls[-1][1], {'urls': [URL], 'extract_depth': 'basic'})
        await asyncio.to_thread(tools.call, 'read_webpage', {'url': URL})
        with self.assertRaises(ValueError):
            await asyncio.to_thread(tools.call, 'read_webpage', {'url': URL})

    async def test_unsearched_or_excluded_url_rejected(self):
        client, tools = await self.setup_tools()
        for url in ['https://example.org/unsearched', 'https://example.org/online-retail-ii']:
            with self.assertRaises(ValueError):
                await asyncio.to_thread(tools.call, 'read_webpage', {'url': url})
        self.assertEqual(len(client.calls), 1)

    async def test_read_before_search_rejected(self):
        tools = SearchTools(FakeClient(), SEARCH, asyncio.get_running_loop(), 'dummy-secret')
        with self.assertRaises(ValueError):
            await asyncio.to_thread(tools.call, 'read_webpage', {'url': URL})

    async def test_failed_empty_mismatched_and_missing_are_not_success(self):
        for mode in ['error', 'empty', 'mismatch', 'missing']:
            _, tools = await self.setup_tools(mode)
            result = await asyncio.to_thread(tools.call, 'read_webpage', {'url': URL})
            self.assertFalse(result['ok'], mode)

    async def test_nonpublic_urls_rejected(self):
        for url in ['file:///etc/passwd', 'http://localhost/x', 'http://127.0.0.1/',
                    'http://10.0.0.1/', 'https://user:password@example.org/x', 'http://[::1]/']:
            self.assertFalse(public_url(url), url)
        self.assertTrue(public_url(URL))

    async def test_read_limit_resets_for_new_task(self):
        _, tools = await self.setup_tools()
        await asyncio.to_thread(tools.call, 'read_webpage', {'url': URL})
        fresh = SearchTools(FakeClient(), SEARCH, asyncio.get_running_loop(), 'dummy-secret')
        self.assertEqual(fresh.read_count, 0)
        self.assertEqual(fresh.allowed_urls, set())

    async def test_service_exposes_and_records_reader(self):
        @contextlib.asynccontextmanager
        async def fake_connect(key):
            yield FakeClient(), SEARCH
        def factory(memory, definitions, rules):
            self.assertIn('read_webpage', [t['function']['name'] for t in definitions])
            def complete(messages, *args):
                count = sum(m['role'] == 'tool' for m in messages)
                if count < 2:
                    name, arguments = ('web_search', {'query': 'UCI Online Retail source'}) if count == 0 else ('read_webpage', {'url': URL})
                    return {'role': 'assistant', 'tool_calls': [{'id': str(count), 'type': 'function',
                            'function': {'name': name, 'arguments': json.dumps(arguments)}}]}
                return {'role': 'assistant', 'content': 'Read the source'}
            return complete
        with tempfile.TemporaryDirectory() as temp, patch('tavily_mcp_bridge.connect_search', fake_connect), contextlib.redirect_stdout(io.StringIO()):
            service = AgentService(temp, {'TAVILY_API_KEY': 'dummy-secret'}, completion_factory=factory)
            record = await service.execute('demo', 'r1', 'source', enable_web=True)
        self.assertEqual(record['status'], 'answered')
        self.assertEqual(record['web_search_calls'], 1)
        self.assertEqual(record['web_read_calls'], 1)
        self.assertEqual([c['name'] for c in record['calls']], ['web_search', 'read_webpage'])


if __name__ == '__main__':
    unittest.main(verbosity=2)

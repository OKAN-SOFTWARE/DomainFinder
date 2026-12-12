import io
import json
import sqlite3
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

import DomainFinder as finder


class Response(io.BytesIO):
    status = 200

    def __init__(self, body, url):
        super().__init__(body)
        self.url = url

    def geturl(self):
        return self.url


class DomainFinderTests(unittest.TestCase):
    def setUp(self):
        self.url = finder.RDAP + 'example.com'
        self.client = finder.RDAPClient(delay=0, retries=0)

    def error(self, status, body=b'', url=None):
        return HTTPError(url or self.url, status, 'test', {}, io.BytesIO(body))

    def test_registered(self):
        body = json.dumps({'objectClassName': 'domain', 'ldhName': 'EXAMPLE.COM'}).encode()
        with patch.object(finder, 'urlopen', return_value=Response(body, self.url)):
            self.assertEqual(self.client.check('example').status, 'registered')

    def test_empty_404(self):
        with patch.object(finder, 'urlopen', side_effect=self.error(404)):
            self.assertEqual(self.client.check('example').status, 'unregistered')

    def test_json_404(self):
        with patch.object(finder, 'urlopen', side_effect=self.error(404, b'{"errorCode":404}')):
            self.assertEqual(self.client.check('example').status, 'unregistered')

    def test_unexpected_404(self):
        for err in (self.error(404, b'<html>Not found</html>'), self.error(404, url='https://example.org/')):
            with patch.object(finder, 'urlopen', side_effect=err):
                self.assertEqual(self.client.check('example').status, 'unknown')

    def test_rate_limit(self):
        with patch.object(finder, 'urlopen', side_effect=self.error(429)):
            result = self.client.check('example')
            self.assertEqual(result.status, 'unknown')
            self.assertTrue(result.stop)

    def test_generation_unique_filtered(self):
        candidates = finder.generate('mixed', 500, 42, 6, 12, ('news', 'veri'), (), set())
        names = [c.name for c in candidates]
        self.assertEqual(len(names), 500)
        self.assertEqual(len(set(names)), 500)
        self.assertTrue(all(6 <= len(n) <= 12 and 'news' not in n and 'veri' not in n for n in names))

    def test_history(self):
        db = sqlite3.connect(':memory:')
        try:
            finder.init_history(db)
            finder.save_history(db, finder.Candidate('example', 'file', 80), finder.Result('registered', 'test'), finder.utc_now())
            self.assertEqual(finder.cached_names(db), {'example'})
        finally:
            db.close()

    def test_normalize(self):
        self.assertEqual(finder.normalize(' Example.COM '), 'example')
        with self.assertRaises(ValueError):
            finder.normalize('example.net')


if __name__ == '__main__':
    unittest.main()

import os
import tempfile
import unittest
import admin_store

class AdminStoreTests(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix='.sqlite3')
        os.close(fd)
        admin_store.init_db(self.path)

    def tearDown(self):
        if os.path.exists(self.path):
            os.remove(self.path)

    def test_aggregates_event_types(self):
        for kind in ('visit', 'visit', 'image_encrypt', 'image_decrypt', 'text_encrypt'):
            admin_store.record(self.path, kind)
        data = admin_store.dashboard_data(self.path, 7)
        self.assertEqual(data['visitors'], 2)
        self.assertEqual(data['image_encryptions'], 2)
        self.assertEqual(data['text_encryptions'], 1)
        self.assertEqual(len(data['daily']), 7)
        self.assertEqual(len(data['recent']), 5)

    def test_unknown_event_is_ignored(self):
        admin_store.record(self.path, 'password_was_seen')
        data = admin_store.dashboard_data(self.path, 7)
        self.assertEqual(data['visitors'], 0)
        self.assertEqual(data['image_encryptions'], 0)
        self.assertEqual(data['text_encryptions'], 0)

if __name__ == '__main__':
    unittest.main()

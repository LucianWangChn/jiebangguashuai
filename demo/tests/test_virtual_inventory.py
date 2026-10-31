import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from tools.personalization.development import candidate_inventory, verify_source_attribution
from tools.personalization.domain import AppError


class VirtualInventoryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        subprocess.run(['git','init','--quiet'],cwd=self.root,check=True)
        (self.root/'capability.py').write_text('def apply(state,value): return value\n')
        directory=self.root/'.codeartsdoer';(directory/'skills').mkdir(parents=True)
        (directory/'skills/ProjectSkillStatus.txt').write_bytes(b'')
        (directory/'.gitignore').write_bytes(b'node_modules\npackage.json\npackage-lock.json\nbun.lock\n.gitignore')
        (directory/'package.json').write_bytes(b'{\n  "dependencies": {\n    "@opencode-ai/plugin": "26.8.8"\n  }\n}')
    def tearDown(self):self.temp.cleanup()
    def test_only_exact_fixed_bootstrap_files_are_separated(self):
        result=candidate_inventory(self.root)
        self.assertEqual(result['business_paths'],['capability.py'])
        self.assertEqual(len(result['cli_bootstrap_metadata']),3)
    def test_nonempty_status_marker_is_rejected(self):
        (self.root/'.codeartsdoer/skills/ProjectSkillStatus.txt').write_text('unexpected')
        with self.assertRaises(AppError):candidate_inventory(self.root)
    def test_changed_dependency_manifest_is_rejected(self):
        (self.root/'.codeartsdoer/package.json').write_text('{"dependencies":{"unexpected":"1"}}')
        with self.assertRaises(AppError):candidate_inventory(self.root)
    def test_ignored_unexpected_file_is_not_hidden_from_acceptance(self):
        (self.root/'.git/info/exclude').write_text('hidden.py\n')
        (self.root/'hidden.py').write_text('unexpected')
        with self.assertRaises(AppError):candidate_inventory(self.root)
    def test_nested_git_directory_cannot_hide_candidate_files(self):
        nested=self.root/'.codeartsdoer/.git'
        nested.mkdir();(nested/'unexpected.py').write_text('unexpected')
        with self.assertRaises(AppError):candidate_inventory(self.root)
    def test_generated_source_is_bound_to_actual_completed_write(self):
        source='def apply(state,value): return value\n'
        raw=json.dumps({'type':'tool_use','part':{'tool':'write','state':{'status':'completed','input':{'content':source}}}})
        self.assertEqual(len(verify_source_attribution(raw,source)),64)
        with self.assertRaises(AppError):verify_source_attribution(raw,source+'# supervisor edit\n')

import json
import os
import tempfile
import unittest
from pathlib import Path
from tools.personalization.development_model import product_model, prepare_product_model, DEFAULT_MODEL, PLAN_MODEL, PLAN_BASE
from tools.personalization.domain import AppError

class ModelRouteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / '.local/codearts-product-runtime/config/maas-plan.json'
        self.path.parent.mkdir(parents=True)
    def write(self, **patch):
        self.path.write_text(json.dumps(dict(api_key='test-key-'+'x'*40, base_url=PLAN_BASE, model='deepseek-v4.1-flash') | patch))
        self.path.chmod(0o600)
    def test_existing_builtin_without_plan_config(self):
        self.assertEqual(product_model(self.root), (DEFAULT_MODEL, None))
    def test_plan_configuration_bound_to_explicit_model_and_host(self):
        self.write()
        model, config = product_model(self.root)
        self.assertEqual(model, PLAN_MODEL)
        self.assertEqual(config['provider']['maas-plan']['options']['baseURL'], PLAN_BASE)
    def test_invalid_route_never_silently_falls_back_or_discloses_key(self):
        for patch in [{'base_url':'https://example.com'}, {'base_url':PLAN_BASE+'?token=x'}, {'model':'other-model'}, {'api_key':'short'}]:
            self.write(**patch)
            with self.assertRaises(AppError) as exc: product_model(self.root)
            self.assertNotIn('test-key', str(exc.exception))
    def test_task_config_is_private_and_no_overwrite(self):
        self.write();runtime=self.root/'runtime';(runtime/'config').mkdir(parents=True)
        self.assertEqual(prepare_product_model(self.root,runtime),PLAN_MODEL)
        path=runtime/'config/codearts_cli.json'
        if os.name!='nt':self.assertEqual(path.stat().st_mode & 0o077,0)
        with self.assertRaises(FileExistsError):prepare_product_model(self.root,runtime)
    def test_public_or_malformed_plan_config_refused(self):
        self.write();self.path.write_text('{bad')
        with self.assertRaises(AppError):product_model(self.root)
        if os.name!='nt':
            self.write();self.path.chmod(0o644)
            with self.assertRaises(AppError):product_model(self.root)

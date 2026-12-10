import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("loti_deploy", Path(__file__).resolve().parents[1] / "scripts/deploy-loti-ingress.py")
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)


class ReloadRecoveryTests(unittest.TestCase):
    def exercise(self, failure):
        with tempfile.TemporaryDirectory() as temp:
            live = Path(temp)
            target = live / deploy.FILENAME
            old = b"previous valid configuration\n"
            target.write_bytes(old)
            (live / "neighbor.conf").write_bytes(b"neighbor unchanged\n")
            service = {"Version": {"Index": 7}, "Spec": {"TaskTemplate": {"ContainerSpec": {
                "Image": "fixture:nginx", "Mounts": [{"Target": "/etc/nginx/conf.d", "Type": "bind", "ReadOnly": True, "Source": str(live)}]
            }}}}
            reloads = []
            validations = []
            failed = False
            def run(*args, **kwargs):
                nonlocal failed
                if args[:2] == ("docker", "ps"):
                    return b"fixture-proxy\n"
                if args[:2] == ("docker", "inspect"):
                    return json.dumps([{"State": {"Health": {"Status": "healthy"}}}]).encode()
                if args[:2] == ("docker", "cp"):
                    shutil.copytree(live, args[3], dirs_exist_ok=True)
                    return b""
                if args[:2] == ("docker", "run"):
                    if "input" in kwargs:
                        target.write_bytes(kwargs["input"])
                    return b""
                if args[:2] == ("docker", "exec"):
                    action = "reload" if args[-1] == "reload" else "validate"
                    (reloads if action == "reload" else validations).append(target.read_bytes())
                    if failure == action and not failed:
                        failed = True
                        raise subprocess.CalledProcessError(1, args)
                    return b""
                raise AssertionError(args)
            with patch.object(deploy, "LOCK_PATH", live / ".deployment.lock"), patch.object(deploy, "inspect", return_value=service), patch.object(deploy, "run", side_effect=run), patch("sys.argv", ["deploy-loti-ingress.py"]):
                if failure:
                    with self.assertRaises(subprocess.CalledProcessError):
                        deploy.main()
                    self.assertEqual(target.read_bytes(), old)
                    self.assertEqual(reloads[-1], old, "Recovery must reload the restored configuration")
                    self.assertEqual(validations[-1], old, "Recovery must validate the restored configuration")
                else:
                    deploy.main()
                    self.assertEqual(target.read_bytes(), (deploy.ROOT / "sites/loti-prod.conf.template").read_bytes())
                    self.assertEqual(len(reloads), 1)
            self.assertEqual((live / "neighbor.conf").read_bytes(), b"neighbor unchanged\n")

    def test_reload_failure_restores_and_reloads_previous_configuration(self):
        self.exercise("reload")

    def test_validation_failure_restores_and_reloads_previous_configuration(self):
        self.exercise("validate")

    def test_success_installs_candidate_and_preserves_neighbors(self):
        self.exercise(None)


if __name__ == "__main__":
    unittest.main()

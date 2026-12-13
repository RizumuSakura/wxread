import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


def _cron_minutes_of_day(cron: str) -> int:
    """把 UTC cron 的「时:分」换成当天 CST 的分钟数（UTC+8，无夏令时）。"""
    minute, hour = (int(part) for part in cron.split()[:2])
    return ((hour * 60 + minute) + 8 * 60) % (24 * 60)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.reading = yaml.load((ROOT / ".github/workflows/deploy.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
        self.login = yaml.load((ROOT / ".github/workflows/login.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader)

    def test_cloud_login_has_no_public_password_or_otp_input(self):
        self.assertEqual(self.login["on"]["workflow_dispatch"], {})
        environment = self.login["jobs"]["login"]["env"]
        self.assertEqual(environment["WXREAD_QR_PASSWORD"], "${{ secrets.WXREAD_QR_PASSWORD }}")
        # gh-pages 发布一次性二维码页面需要写权限，其余仍是最小权限。
        self.assertEqual(self.login["permissions"], {"contents": "write"})
        self.assertNotIn("WXREAD_LOGIN_OTP", (ROOT / ".github/workflows/login.yml").read_text(encoding="utf-8"))
        self.assertNotIn("resume_run_id", (ROOT / ".github/workflows/login.yml").read_text(encoding="utf-8"))

    def test_login_and_reading_share_non_cancelling_session_lock(self):
        self.assertEqual(self.login["concurrency"], self.reading["concurrency"])
        self.assertEqual(self.login["concurrency"]["cancel-in-progress"], "false")
        self.assertEqual(self.login["jobs"]["login"]["environment"], "AutoRead")
        self.assertEqual(self.reading["jobs"]["deploy"]["environment"], "AutoRead")

    def test_qr_is_published_online_before_waiting_and_retired_after(self):
        steps = self.login["jobs"]["login"]["steps"]
        names = [step.get("name", "") for step in steps]
        publish = next(i for i, step in enumerate(steps) if step.get("id") == "publish")
        wait = next(i for i, step in enumerate(steps) if step.get("id") == "wait")
        retire = next(i for i, step in enumerate(steps) if step.get("name") == "Retire the published QR")
        self.assertLess(publish, wait)
        self.assertLess(wait, retire)
        self.assertIn("GITHUB_TOKEN", steps[publish]["env"])
        self.assertIn("gh-pages", steps[publish]["run"])
        self.assertIn("qr.png", steps[publish]["run"])
        self.assertIn("$GITHUB_STEP_SUMMARY", steps[publish]["run"])
        # The summary shows the QR itself, so no attachment has to be downloaded.
        self.assertIn("![扫码登录二维码]", steps[publish]["run"])
        self.assertEqual(steps[retire]["if"], "${{ steps.wait.outputs.authenticated == 'true' }}")
        self.assertNotIn("加密", " ".join(names))
        self.assertEqual(self.login["permissions"], {"contents": "write"})

    def test_no_public_artifact_or_download_path_remains(self):
        steps = self.login["jobs"]["login"]["steps"]
        self.assertEqual([step for step in steps if step.get("uses", "").startswith("actions/upload-artifact@")], [])
        self.assertNotIn("download-artifact", yaml.dump(self.login))
        self.assertNotIn("wxread-login-qr", yaml.dump(self.login))

    def test_user_inputs_are_passed_through_environment_not_shell_source(self):
        for definition in (self.login, self.reading):
            for job in definition["jobs"].values():
                self.assertIn("runs-on", job)
                for step in job["steps"]:
                    if "run" in step:
                        self.assertNotIn("${{ inputs.", step["run"])

    def test_cache_does_not_publish_plaintext_keys_and_login_is_save_on_success(self):
        steps = self.login["jobs"]["login"]["steps"]
        save = next(item for item in steps if item.get("uses", "").startswith("actions/cache/save@"))
        self.assertIn("authenticated == 'true'", save["if"])
        self.assertNotIn("login.key", save["with"]["path"])
        self.assertIn(".state/login.enc", save["with"]["path"])

    def test_reading_step_is_plain_python_without_a_node_cache_sdk(self):
        steps = self.reading["jobs"]["deploy"]["steps"]
        reading = next(item for item in steps if item.get("name", "").startswith("Run reading task"))
        self.assertIn("python main.py", reading["run"])
        self.assertNotIn("GITHUB_TOKEN", reading["env"])
        self.assertNotIn("WXREAD_CACHE_PREFIX", reading["env"])
        self.assertFalse(any(item.get("uses", "").startswith("actions/setup-node@") for item in steps))
        self.assertFalse(any("npm ci" in item.get("run", "") for item in steps))
        self.assertFalse(any(item.get("uses", "").startswith("./.github/actions/") for item in steps))
        self.assertFalse((ROOT / ".github/actions/reading").exists())

    def test_schedule_is_redundant_because_the_queue_is_unreliable(self):
        self.assertEqual(
            [item["cron"] for item in self.reading["on"]["schedule"]],
            ["17 3 * * *", "47 9 * * *", "17 12 * * *", "17 18 * * *"],
        )
        self.assertEqual(self.reading["concurrency"]["group"], "wxread-session-${{ github.repository }}")

    def test_crons_cover_the_observed_queue_delay_without_a_gap(self):
        """延迟 0–26 小时之间，每晚至少有一条 cron 落在可接受的到达区间。"""
        arrivals = [_cron_minutes_of_day(item["cron"]) for item in self.reading["on"]["schedule"]]
        for delay_minutes in range(0, 27 * 60, 5):
            reaches = [
                (arrival + delay_minutes) % (24 * 60) for arrival in arrivals
            ]
            self.assertTrue(
                any(minute >= 19 * 60 + 30 or minute < 5 * 60 for minute in reaches),
                f"延迟 {delay_minutes} 分钟时，四条 cron 都没落在 19:30–05:00（CST）",
            )

    def test_a_second_run_of_the_same_night_is_skipped_unless_forced(self):
        steps = self.reading["jobs"]["deploy"]["steps"]
        day = next(item for item in steps if item.get("id") == "day")
        restore = next(item for item in steps if item.get("id") == "done")
        reading = next(item for item in steps if item.get("name", "").startswith("Run reading task"))
        claim = next(item for item in steps if item.get("name") == "Claim tonight before reading")
        publish = next(item for item in steps if item.get("name") == "Publish tonight's claim")
        self.assertIn("TZ=Asia/Shanghai", day["run"])
        # 定时任务与外部定时器的 dispatch 都去重；只有勾了 force 才绕开标记立即执行。
        self.assertEqual(restore["if"], "${{ !inputs.force }}")
        self.assertEqual(restore["with"]["key"], "wxread-done-${{ steps.day.outputs.day }}")
        self.assertLess(steps.index(day), steps.index(restore))
        # 先占坑再读：01:00 开始的那次与 02:17 才到的那次不会各读两小时。
        self.assertLess(steps.index(restore), steps.index(claim))
        self.assertLess(steps.index(claim), steps.index(publish))
        self.assertLess(steps.index(publish), steps.index(reading))
        self.assertEqual(publish["with"]["key"], "wxread-done-${{ steps.day.outputs.day }}")
        for step in (claim, publish):
            self.assertNotIn("github.event_name", step["if"])
            self.assertIn("steps.done.outputs.cache-hit != 'true'", step["if"])
        self.assertIn("steps.done.outputs.cache-hit != 'true'", reading["if"])

    def test_a_failed_night_releases_its_claim_so_it_can_be_retried(self):
        deploy = self.reading["jobs"]["deploy"]
        steps = deploy["steps"]
        release = next(item for item in steps if item.get("name") == "Release tonight's claim after a failure")
        reading = next(item for item in steps if item.get("name", "").startswith("Run reading task"))
        self.assertTrue(release["if"].startswith("${{ failure()"))
        self.assertIn("steps.done.outputs.cache-hit != 'true'", release["if"])
        self.assertLess(steps.index(reading), steps.index(release))
        self.assertEqual(release["env"]["GH_TOKEN"], "${{ secrets.GITHUB_TOKEN }}")
        self.assertIn("actions/caches", release["run"])
        self.assertIn("-X DELETE", release["run"])
        self.assertTrue(release.get("continue-on-error"))
        # 删缓存需要 actions: write，同时保留 checkout 需要的 contents: read。
        self.assertEqual(deploy["permissions"], {"contents": "read", "actions": "write"})

    def test_long_wait_is_split_into_its_own_job_before_the_reading_job(self):
        window = self.reading["jobs"]["window"]
        deploy = self.reading["jobs"]["deploy"]
        self.assertEqual(window["outputs"], {"window_ok": "${{ steps.gate.outputs.window_ok }}"})
        self.assertEqual(deploy["needs"], "window")
        self.assertEqual(deploy["if"], "${{ needs.window.outputs.window_ok == 'true' }}")
        # 6 小时硬上限：两个 job 各自留足预算。
        self.assertLessEqual(int(window["timeout-minutes"]), 360)
        self.assertLessEqual(int(deploy["timeout-minutes"]), 360)

    def test_window_job_sleeps_to_the_handoff_point(self):
        steps = self.reading["jobs"]["window"]["steps"]
        gate = next(item for item in steps if item.get("id") == "gate")
        self.assertEqual(gate["run"], "python start_window.py")
        self.assertEqual(
            gate["env"],
            {
                "WXREAD_FORCE_WINDOW": "${{ inputs.force }}",
                "WXREAD_WAKE_LEAD_SECONDS": "1800",
            },
        )
        self.assertEqual(gate["timeout-minutes"], "320")

    def test_deploy_reweaves_the_clock_to_exactly_one(self):
        steps = self.reading["jobs"]["deploy"]["steps"]
        gate = next(item for item in steps if item.get("name", "").startswith("Wait until exactly 01:00"))
        self.assertEqual(gate["run"], "python start_window.py")
        self.assertEqual(gate["env"], {"WXREAD_FORCE_WINDOW": "${{ inputs.force }}"})
        reading = next(item for item in steps if item.get("name", "").startswith("Run reading task"))
        self.assertEqual(
            reading["if"],
            "${{ steps.gate.outputs.window_ok == 'true' && steps.done.outputs.cache-hit != 'true' }}",
        )
        self.assertLess(steps.index(gate), steps.index(reading))
        self.assertTrue((ROOT / "start_window.py").is_file())

    def test_force_input_is_a_boolean_defaulting_to_off(self):
        force = self.reading["on"]["workflow_dispatch"]["inputs"]["force"]
        self.assertEqual((force["type"], force["default"]), ("boolean", "false"))

    def test_cloud_login_migrates_the_v2_cache_without_a_password_derived_key(self):
        steps = self.reading["jobs"]["deploy"]["steps"]
        migrate = next(item for item in steps if item.get("name", "").startswith("Migrate the v2"))
        self.assertEqual(migrate["with"]["restore-keys"], "${{ steps.cache.outputs.legacy_cache_prefix }}")
        self.assertEqual(Path(ROOT / "actions_login.py").read_text(encoding="utf-8").count('legacy_prefix = "wxread-login-v2-"'), 1)

    def test_checkpoint_cache_paths_match_existing_restore_version(self):
        expected = [".state/login.enc", ".state/cookies.enc", ".state/device.json"]
        for definition in (self.login, self.reading):
            for item in definition["jobs"]["login" if definition is self.login else "deploy"]["steps"]:
                if item.get("uses", "").startswith("actions/cache/") and ".state/login.enc" in item["with"]["path"]:
                    self.assertEqual(item["with"]["path"].splitlines(), expected)


if __name__ == "__main__":
    unittest.main()

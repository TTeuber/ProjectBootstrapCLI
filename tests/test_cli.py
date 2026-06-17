import contextlib
import io
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bootstrapbot.cli import main


class CliTests(unittest.TestCase):
    def run_cli(self, args):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = main(args)
        return result, stdout.getvalue(), stderr.getvalue()

    def run_cli_in_dir(self, args, cwd):
        original_cwd = Path.cwd()
        os.chdir(cwd)
        try:
            return self.run_cli(args)
        finally:
            os.chdir(original_cwd)

    def test_dry_run_lists_project_files(self):
        with tempfile.TemporaryDirectory() as directory:
            result, stdout, stderr = self.run_cli_in_dir([
                "new",
                "juce-plugin",
                "My Delay",
                "--dry-run",
            ], directory)

        self.assertEqual(result, 0)
        self.assertIn(f"Would create juce-plugin project at {Path(directory).resolve() / 'My-Delay'}", stdout)
        self.assertIn("CMakeLists.txt", stdout)
        self.assertEqual(stderr, "")

    def test_dot_generates_project_in_current_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            project_dir = Path(directory) / "CurrentProject"
            project_dir.mkdir()

            result, stdout, stderr = self.run_cli_in_dir([
                "new",
                "juce-plugin",
                ".",
                "--juce-dir",
                "/tmp/JUCE",
                "--no-git",
            ], project_dir)

            self.assertEqual(result, 0)
            self.assertIn(f"Created juce-plugin project at {project_dir.resolve()}", stdout)
            self.assertEqual(stderr, "")
            self.assertTrue((project_dir / "CMakeLists.txt").exists())

            cmake = (project_dir / "CMakeLists.txt").read_text()
            self.assertIn("project(CurrentProject VERSION 0.1.0 LANGUAGES C CXX)", cmake)

    def test_dot_requires_empty_current_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            project_dir = Path(directory) / "CurrentProject"
            project_dir.mkdir()
            (project_dir / "existing.txt").write_text("already here")

            result, stdout, stderr = self.run_cli_in_dir([
                "new",
                "juce-plugin",
                ".",
                "--no-git",
            ], project_dir)

            self.assertEqual(result, 1)
            self.assertEqual(stdout, "")
            self.assertIn("already exists and is not empty", stderr)

    def test_generates_juce_plugin_project(self):
        with tempfile.TemporaryDirectory() as directory:
            result, stdout, stderr = self.run_cli_in_dir([
                "new",
                "juce-plugin",
                "My Delay",
                "--juce-dir",
                "/tmp/JUCE",
                "--company",
                "Acme Audio",
                "--bundle-prefix",
                "com.acme",
                "--no-git",
            ], directory)

            project_dir = Path(directory) / "My-Delay"
            self.assertEqual(result, 0)
            self.assertIn("Created juce-plugin project", stdout)
            self.assertEqual(stderr, "")
            self.assertTrue((project_dir / "CMakeLists.txt").exists())
            self.assertTrue((project_dir / "Source" / "PluginProcessor.cpp").exists())
            self.assertTrue((project_dir / "build").exists())
            self.assertTrue((project_dir / "run").exists())
            self.assertFalse((project_dir / "CMakeUserPresets.json").exists())

            build_mode = (project_dir / "build").stat().st_mode
            run_mode = (project_dir / "run").stat().st_mode
            self.assertTrue(build_mode & stat.S_IXUSR)
            self.assertTrue(run_mode & stat.S_IXUSR)

            cmake = (project_dir / "CMakeLists.txt").read_text()
            self.assertIn("project(MyDelay VERSION 0.1.0 LANGUAGES C CXX)", cmake)
            self.assertIn('COMPANY_NAME "Acme Audio"', cmake)
            self.assertIn('BUNDLE_ID "com.acme.my-delay"', cmake)
            self.assertIn("file(GLOB_RECURSE SOURCE_FILES CONFIGURE_DEPENDS", cmake)
            self.assertIn("COPY_PLUGIN_AFTER_BUILD FALSE", cmake)
            self.assertIn("$<$<OR:$<CONFIG:Release>,$<CONFIG:RelWithDebInfo>>:juce::juce_recommended_lto_flags>", cmake)

            processor_header = (project_dir / "Source" / "PluginProcessor.h").read_text()
            editor_header = (project_dir / "Source" / "PluginEditor.h").read_text()
            self.assertIn("#include <juce_audio_processors/juce_audio_processors.h>", processor_header)
            self.assertIn("#include <juce_gui_basics/juce_gui_basics.h>", editor_header)
            self.assertNotIn("JuceHeader.h", processor_header)
            self.assertNotIn("JuceHeader.h", editor_header)

            public_presets = (project_dir / "CMakePresets.json").read_text()
            self.assertIn('"relwithdebinfo"', public_presets)
            self.assertIn('"buildPresets"', public_presets)
            self.assertIn('"JUCE_DIR": "$env{JUCE_DIR}"', public_presets)
            self.assertIn('"binaryDir": "${sourceDir}/cmake-build/debug"', public_presets)

            processor = (project_dir / "Source" / "PluginProcessor.cpp").read_text()
            self.assertIn("TODO: Serialize parameters/state", processor)
            self.assertIn("TODO: Restore parameters/state", processor)

            readme = (project_dir / "README.md").read_text()
            self.assertIn("./build AU", readme)
            self.assertIn("./build Standalone", readme)
            self.assertIn("./run Standalone", readme)
            self.assertIn('export JUCE_DIR="/path/to/JUCE"', readme)

            build_script = (project_dir / "build").read_text()
            run_script = (project_dir / "run").read_text()
            self.assertIn('cmake --build --preset "$preset" --target "MyDelay_${target}"', build_script)
            self.assertIn('open "cmake-build/${build_dir}/MyDelay_artefacts/${config_name}/Standalone/My Delay.app"', run_script)

    def test_default_dir_uses_configured_projects_dir(self):
        with tempfile.TemporaryDirectory() as projects_dir:
            config = {
                "projects_dir": Path(projects_dir),
                "juce_dir": Path("/tmp/JUCE"),
            }

            with patch("bootstrapbot.cli.load_config", return_value=config):
                result, stdout, stderr = self.run_cli([
                    "new",
                    "juce-plugin",
                    "Default Dir Test",
                    "--default-dir",
                    "--no-git",
                ])

            project_dir = Path(projects_dir).resolve() / "Default-Dir-Test"
            self.assertEqual(result, 0)
            self.assertIn(f"Created juce-plugin project at {project_dir}", stdout)
            self.assertEqual(stderr, "")
            self.assertTrue((project_dir / "CMakeLists.txt").exists())

    def test_doctor_accepts_valid_juce_path(self):
        with tempfile.TemporaryDirectory() as directory:
            juce_dir = Path(directory) / "JUCE"
            juce_dir.mkdir()
            (juce_dir / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.22)\n")

            with patch("bootstrapbot.cli.shutil.which", return_value="/usr/local/bin/tool"):
                result, stdout, stderr = self.run_cli([
                    "doctor",
                    "--juce-dir",
                    str(juce_dir),
                ])

        self.assertEqual(result, 0)
        self.assertIn("[ok] JUCE_DIR", stdout)
        self.assertEqual(stderr, "")


if __name__ == "__main__":
    unittest.main()

import contextlib
import io
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bootstrapbot.cli import default_config, main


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
                "--formats",
                "VST3,AU,Standalone",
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
            self.assertIn('"binaryDir": "${sourceDir}/cmake-build-debug/debug"', public_presets)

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
            self.assertIn("Usage: ./build [all|VST3|AU|Standalone]", build_script)
            self.assertIn('debug)\n    build_dir="cmake-build-debug/debug"', run_script)
            self.assertIn('standalone_dir="${build_dir}/MyDelay_artefacts/${config_name}/Standalone"', run_script)
            self.assertIn('open "$mac_app"', run_script)

    def test_generates_tracktion_sandbox_project(self):
        with tempfile.TemporaryDirectory() as directory:
            result, stdout, stderr = self.run_cli_in_dir([
                "new",
                "tracktion-sandbox",
                "Clip Render Test",
                "--no-git",
            ], directory)

            project_dir = Path(directory) / "Clip-Render-Test"
            self.assertEqual(result, 0)
            self.assertIn("Created tracktion-sandbox project", stdout)
            self.assertEqual(stderr, "")
            self.assertTrue((project_dir / "CMakeLists.txt").exists())
            self.assertTrue((project_dir / "CMakePresets.json").exists())
            self.assertTrue((project_dir / "Source" / "Main.cpp").exists())
            self.assertTrue((project_dir / "build").exists())
            self.assertTrue((project_dir / "run").exists())

            self.assertTrue((project_dir / "build").stat().st_mode & stat.S_IXUSR)
            self.assertTrue((project_dir / "run").stat().st_mode & stat.S_IXUSR)

            cmake = (project_dir / "CMakeLists.txt").read_text()
            self.assertIn("project(ClipRenderTest VERSION 0.1.0 LANGUAGES C CXX)", cmake)
            self.assertIn("TRACKTION_ENGINE_DIR is not set", cmake)
            self.assertIn("JUCE_DIR is not set", cmake)
            self.assertIn("set(TE_ADD_EXAMPLES OFF", cmake)
            self.assertIn('add_subdirectory("${JUCE_DIR}"', cmake)
            self.assertIn("tracktion::tracktion_engine", cmake)
            self.assertIn("juce::juce_events", cmake)

            presets = (project_dir / "CMakePresets.json").read_text()
            self.assertIn('"JUCE_DIR": "$env{JUCE_DIR}"', presets)
            self.assertIn('"TRACKTION_ENGINE_DIR": "$env{TRACKTION_ENGINE_DIR}"', presets)
            self.assertIn('"binaryDir": "${sourceDir}/cmake-build-debug/debug"', presets)

            main_cpp = (project_dir / "Source" / "Main.cpp").read_text()
            self.assertIn("juce::ScopedJuceInitialiser_GUI", main_cpp)
            self.assertIn('tracktion::Engine engine { "Clip Render Test" };', main_cpp)

            readme = (project_dir / "README.md").read_text()
            self.assertIn('export JUCE_DIR="$HOME/Developer/AudioDeps/JUCE"', readme)
            self.assertIn('export TRACKTION_ENGINE_DIR="$HOME/Developer/AudioDeps/tracktion_engine"', readme)
            self.assertIn("./run", readme)

            run_script = (project_dir / "run").read_text()
            self.assertIn('debug)\n    build_dir="cmake-build-debug/debug"', run_script)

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

    def test_default_plugin_formats_are_platform_specific(self):
        with patch("bootstrapbot.cli.sys.platform", "darwin"):
            self.assertEqual(default_config()["plugin_formats"], ["VST3", "AU", "Standalone"])

        with patch("bootstrapbot.cli.sys.platform", "linux"):
            self.assertEqual(default_config()["plugin_formats"], ["VST3", "Standalone"])

    def test_linux_default_juce_plugin_omits_au(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch("bootstrapbot.cli.sys.platform", "linux"):
                result, stdout, stderr = self.run_cli_in_dir([
                    "new",
                    "juce-plugin",
                    "Linux Plugin",
                    "--juce-dir",
                    "/tmp/JUCE",
                    "--no-git",
                ], directory)

            project_dir = Path(directory) / "Linux-Plugin"
            readme = (project_dir / "README.md").read_text()
            build_script = (project_dir / "build").read_text()

        self.assertEqual(result, 0)
        self.assertIn("Created juce-plugin project", stdout)
        self.assertEqual(stderr, "")
        self.assertIn("./build VST3", readme)
        self.assertIn("./build Standalone", readme)
        self.assertNotIn("./build AU", readme)
        self.assertIn("VST3|Standalone)", build_script)
        self.assertNotIn("AU|VST3|Standalone)", build_script)
        self.assertIn("Usage: ./build [all|VST3|Standalone]", build_script)

    def test_doctor_accepts_valid_juce_path(self):
        with tempfile.TemporaryDirectory() as directory:
            juce_dir = Path(directory) / "JUCE"
            tracktion_engine_dir = Path(directory) / "tracktion_engine"
            juce_dir.mkdir()
            tracktion_engine_dir.mkdir()
            (juce_dir / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.22)\n")
            (tracktion_engine_dir / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.22)\n")

            with patch("bootstrapbot.cli.shutil.which", return_value="mock-tool"):
                result, stdout, stderr = self.run_cli([
                    "doctor",
                    "--juce-dir",
                    str(juce_dir),
                    "--tracktion-engine-dir",
                    str(tracktion_engine_dir),
                ])

        self.assertEqual(result, 0)
        self.assertIn("[ok] JUCE_DIR", stdout)
        self.assertIn("[ok] TRACKTION_ENGINE_DIR", stdout)
        self.assertEqual(stderr, "")


if __name__ == "__main__":
    unittest.main()

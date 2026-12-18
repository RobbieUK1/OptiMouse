"""Following the Omarchy theme colour, and the filled pointer style."""
import importlib.util
import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

spec=importlib.util.spec_from_file_location("optimouse",Path(__file__).resolve().parents[1]/"optimouse.py")
app=importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

GOLD=(0xD9,0xAF,0x5B)


def filled(b,g,r,a):
    raw=(struct.pack('<4sIII',b'Xcur',16,0x10000,1)
         +struct.pack('<III',0xfffd0002,1,28)
         +struct.pack('<9I',36,0xfffd0002,1,1,1,1,0,0,0)+bytes((b,g,r,a)))
    return tuple(app.tint_xcursor(raw,GOLD,'filled')[-4:])


class ThemeColourTests(unittest.TestCase):
    def accent(self, text):
        with TemporaryDirectory() as tmp:
            colors=Path(tmp)/"colors.toml"
            if text is not None: colors.write_text(text)
            with patch.object(app,"THEME_COLORS",colors), \
                 patch.object(app.shutil,"which",return_value=None):
                return app.theme_accent()

    def test_accent_from_theme_file(self):
        self.assertEqual(self.accent('mode = "dark"\naccent = "#d9af5b"\n'),"#D9AF5B")
        self.assertIsNone(self.accent('mode = "dark"\n'))
        self.assertIsNone(self.accent(None))

    def test_active_colour(self):
        data={**app.DEFAULT,"color":"#123456"}
        with patch.object(app,"theme_accent",return_value="#D9AF5B"):
            self.assertEqual(app.active_color({**data,"follow_theme":True}),"#D9AF5B")
            self.assertEqual(app.active_color({**data,"follow_theme":False}),"#123456")
        with patch.object(app,"theme_accent",return_value=None):
            self.assertEqual(app.active_color({**data,"follow_theme":True}),"#123456")

    def changed(self, settings, applied=True):
        with TemporaryDirectory() as tmp, \
             patch.object(app,"APPLY_LOCK",Path(tmp)/"state"/"lock"), \
             patch.object(app,"PERSIST",Path(tmp)/"persist.lua"), \
             patch.object(app,"theme_accent",return_value="#D9AF5B"), \
             patch.object(app,"read_settings",return_value={**app.DEFAULT,**settings}), \
             patch.object(app,"_apply") as apply:
            if applied: app.PERSIST.write_text(app.PERSIST_MARKER+"\n")
            app.theme_changed()
            return apply.called

    def test_theme_change_applies_only_when_needed(self):
        self.assertTrue(self.changed({"active_color":"#111111"}))
        self.assertTrue(self.changed({}))
        self.assertFalse(self.changed({"active_color":"#D9AF5B"}))
        self.assertFalse(self.changed({"follow_theme":False}))
        self.assertFalse(self.changed({},applied=False))


class BarWidgetTests(unittest.TestCase):
    def placed(self, config):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"shell.json"
            path.write_text(config)
            with patch.object(app,"SHELL_CONFIG",path), \
                 patch.object(app,"checked") as command:
                app.place_widget()
                return command.called

    def test_widget_is_only_placed_when_missing(self):
        self.assertFalse(self.placed(
            '{"bar":{"layout":{"left":[],"right":[{"id":"%s"}]}}}'%app.PLUGIN_ID))
        self.assertTrue(self.placed('{"bar":{"layout":{"right":[{"id":"other"}]}}}'))
        self.assertTrue(self.placed('{}'))

    def test_toggle_style(self):
        for before,after in (("outline","filled"),("filled","outline")):
            with TemporaryDirectory() as tmp, \
                 patch.object(app,"APPLY_LOCK",Path(tmp)/"lock"), \
                 patch.object(app,"read_settings",return_value={**app.DEFAULT,"style":before}), \
                 patch.object(app,"_apply") as apply:
                app.toggle_style()
                self.assertEqual(apply.call_args.args[0]["style"],after)


class IntegrationTests(unittest.TestCase):
    def test_launcher_entry_uses_chosen_icon_and_uninstall_removes_it(self):
        with TemporaryDirectory() as tmp:
            home=Path(tmp)
            gtk=home/".config/gtk-3.0/settings.ini"
            gtk.parent.mkdir(parents=True)
            gtk.write_text("[Settings]\ngtk-theme-name=X\ngtk-cursor-theme-name=OptiMouse-A\ngtk-cursor-theme-size=64\n")
            theme=home/"icons/OptiMouse-A"
            theme.mkdir(parents=True)
            (theme/"index.theme").write_text("[Icon Theme]\nName=OptiMouse Custom\n")
            (home/"icons/Other").mkdir()
            with patch.multiple(app,HOME=home,HOOK=home/"hooks/optimouse",DESKTOP=home/"apps/o.desktop",
                                PERSIST=home/"p.lua",SETTINGS=home/"s.json",APPLY_LOCK=home/"lock",
                                ICONS=home/"icons"), patch.object(app,"run"):
                for icon in app.APP_ICONS:
                    app.integrate({**app.DEFAULT,"icon":icon})
                    self.assertIn(f"Icon={app.PLUGIN_DIR}/icons/{icon}.png\n",app.DESKTOP.read_text())
                    self.assertTrue(app.icon_path(icon).is_file())
                self.assertEqual(app.icon_path("../x"),app.icon_path("gilded"))
                self.assertTrue(app.HOOK.stat().st_mode & 0o100)
                app.uninstall()
                self.assertFalse(app.HOOK.exists() or app.DESKTOP.exists() or theme.exists())
                self.assertTrue((home/"icons/Other").exists())
                self.assertEqual(gtk.read_text(),"[Settings]\ngtk-theme-name=X\n")


class AppColourTests(unittest.TestCase):
    def test_window_uses_accent(self):
        css=app.app_css("#D9AF5B")
        self.assertIn("scale highlight { background: #D9AF5B; }",css)
        for accent in ("#D9AF5B","#000000","#FFFFFF","#203060",None):
            self.assertNotIn("@",app.app_css(accent))

    def test_dark_accent_is_lightened_for_black_window(self):
        self.assertNotIn("#203060",app.app_css("#203060"))


class FilledTests(unittest.TestCase):
    def test_body_outline_and_shadow(self):
        self.assertEqual(filled(0,0,0,255),(0x5B,0xAF,0xD9,255))
        self.assertEqual(filled(255,255,255,255),(16,16,16,255))
        self.assertEqual(filled(0,0,0,60),(0,0,0,60))
        self.assertEqual(filled(0,0,0,0),(0,0,0,0))

    def test_stays_premultiplied(self):
        for a in range(1,256):
            for v in (0,a//2,a):
                self.assertTrue(all(c<=a for c in filled(v,v,v,a)[:3]))

    def test_styles_have_separate_themes(self):
        with TemporaryDirectory() as tmp:
            source=Path(tmp)/"source"
            source.mkdir()
            (source/"left_ptr").write_bytes(b"x")
            with patch.object(app,"ICONS",Path(tmp)/"icons"), \
                 patch.object(app,"base_theme",return_value=source):
                self.assertEqual(app.create_theme("#AABBCC"),"OptiMouse-AABBCC")
                self.assertEqual(app.create_theme("#AABBCC","filled"),"OptiMouse-AABBCC-Filled")


if __name__=="__main__":
    unittest.main()

"""Files that OptiMouse did not create must survive Apply and --uninstall."""
import contextlib
import importlib.util
import io
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

spec=importlib.util.spec_from_file_location("optimouse",Path(__file__).resolve().parents[1]/"optimouse.py")
app=importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

class OwnershipTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        moved={name:self.home/getattr(app,name).relative_to(app.HOME) for name in
               ("CONFIG","SETTINGS","ICONS","PERSIST","HOOK","DESKTOP","APPLY_LOCK")}
        for name,value in {**moved,"HOME":self.home}.items():
            patcher=patch.object(app,name,value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher=patch.object(app,"run")
        patcher.start()
        self.addCleanup(patcher.stop)

    def foreign(self,path,text="someone else's\n"):
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(text)
        return path

    def uninstall(self):
        output=io.StringIO()
        with contextlib.redirect_stdout(output): app.uninstall()
        return output.getvalue()

    def test_own_files_are_written_updated_and_removed(self):
        self.assertEqual(app.integrate(app.DEFAULT),[])
        app.persist_cursor("OptiMouse-71FACC",32)
        self.assertTrue(os.access(app.HOOK,os.X_OK))
        self.assertEqual(app.integrate({**app.DEFAULT,"icon":"mint"}),[])
        self.assertIn("mint.png",app.DESKTOP.read_text())
        app.persist_cursor("OptiMouse-71FACC",48)
        self.assertIn('"48"',app.PERSIST.read_text())
        self.assertEqual(self.uninstall(),"")
        for path in (app.HOOK,app.DESKTOP,app.PERSIST): self.assertFalse(os.path.lexists(path),path)

    def test_foreign_files_are_left_alone(self):
        paths=[self.foreign(path) for path in (app.HOOK,app.DESKTOP,app.PERSIST)]
        self.assertEqual(app.integrate(app.DEFAULT),[app.HOOK,app.DESKTOP])
        with self.assertRaisesRegex(RuntimeError,"not made by OptiMouse"):
            app.persist_cursor("OptiMouse-71FACC",32)
        output=self.uninstall()
        for path in paths:
            self.assertEqual(path.read_text(),"someone else's\n")
            self.assertIn(str(path),output)

    def test_links_are_neither_followed_nor_removed(self):
        # Even a target with OptiMouse's own content: it may be someone's copy.
        for path in (app.HOOK,app.DESKTOP):
            app.integrate(app.DEFAULT)
            target=self.foreign(self.home/"dotfiles"/path.name,path.read_text()+"# mine\n")
            before=target.read_text()
            path.unlink()
            path.symlink_to(target)
            self.assertIn(path,app.integrate({**app.DEFAULT,"icon":"mint"}))
            self.uninstall()
            self.assertTrue(path.is_symlink())
            self.assertEqual(target.read_text(),before)

    def test_dangling_link_is_not_written_through(self):
        app.HOOK.parent.mkdir(parents=True)
        app.HOOK.symlink_to(self.home/"missing")
        self.assertEqual(app.integrate(app.DEFAULT),[app.HOOK])
        self.assertFalse((self.home/"missing").exists())

    def test_theme_folders(self):
        source=self.home/"source"
        self.foreign(source/"left_ptr","cursor")
        elsewhere=self.home/"elsewhere"
        self.foreign(elsewhere/"cursors/left_ptr")
        app.ICONS.mkdir(parents=True)
        (app.ICONS/"OptiMouse-111111").symlink_to(elsewhere)
        mine=self.foreign(app.ICONS/"OptiMouse-222222/cursors/left_ptr")
        with patch.object(app,"base_theme",return_value=source):
            for color in ("#111111","#222222"):
                with self.assertRaisesRegex(RuntimeError,"not made by OptiMouse"):
                    app.create_theme(color)
            made=app.ICONS/app.create_theme("#333333")
        self.assertTrue(made.is_dir())
        self.uninstall()
        self.assertFalse(made.exists())
        self.assertEqual(mine.read_text(),"someone else's\n")
        self.assertEqual((elsewhere/"cursors/left_ptr").read_text(),"someone else's\n")

    def test_linked_gtk_settings_stay_linked(self):
        target=self.foreign(self.home/"dotfiles/settings.ini","[Settings]\ngtk-theme-name=Mine\n")
        target.chmod(0o600)
        link=self.home/".config/gtk-3.0/settings.ini"
        link.parent.mkdir(parents=True)
        link.symlink_to(target)
        app.sync_gtk_cursor_settings("OptiMouse-71FACC",32)
        self.assertIn("OptiMouse-71FACC",target.read_text())
        self.uninstall()
        self.assertTrue(link.is_symlink())
        self.assertEqual(target.read_text(),"[Settings]\ngtk-theme-name=Mine\n")
        self.assertEqual(target.stat().st_mode&0o777,0o600)

if __name__=="__main__": unittest.main()

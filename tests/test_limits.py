"""Large or malformed cursor themes must not exhaust memory or stall."""
import importlib.util
import os
import struct
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import cursor_resizer as resizer

def load(name,file):
    spec=importlib.util.spec_from_file_location(name,ROOT/file)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

app=load("optimouse","optimouse.py")
bridge=load("cursor_bridge","cursor-bridge.py")

def xcursor(images,repeat=1):
    """Build a cursor from (nominal, width, height, pixel) images."""
    count=len(images)*repeat
    position=16+12*count
    toc,body=[],b""
    for nominal,w,h,pixel in images:
        toc.append(struct.pack("<III",0xfffd0002,nominal,position+len(body)))
        body+=struct.pack("<9I",36,0xfffd0002,nominal,1,w,h,0,0,50)+struct.pack("<I",pixel)*(w*h)
    return struct.pack("<4sIII",b"Xcur",16,65536,count)+b"".join(toc)*repeat+body

class LimitTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp=Path(tmp.name)

    def huge(self,path):
        path.parent.mkdir(parents=True,exist_ok=True)
        with open(path,"wb") as handle: handle.truncate(resizer.MAX_FILE_BYTES+1)
        return path

    def test_read_cursor_refuses_large_files_and_pipes(self):
        self.assertIsNone(resizer.read_cursor(self.huge(self.tmp/"huge")))
        os.mkfifo(self.tmp/"pipe")
        self.assertIsNone(resizer.read_cursor(self.tmp/"pipe"))
        (self.tmp/"fine").write_bytes(b"1234")
        self.assertEqual(resizer.read_cursor(self.tmp/"fine"),b"1234")
        self.assertIsNone(resizer.read_cursor(self.tmp/"fine",3))

    def test_repeated_images_are_rejected_quickly(self):
        raw=xcursor([(24,1000,1000,0xff123456)],repeat=4000)
        started=time.monotonic()
        self.assertEqual(resizer._frames(raw),[])
        self.assertEqual(app.tint_xcursor(raw,(1,2,3)),raw)
        self.assertLess(time.monotonic()-started,5)
        self.assertEqual(len(resizer._frames(xcursor([(24,8,8,1),(48,16,16,1)]))),2)

    def test_scaling_is_limited_in_total(self):
        raw=xcursor([(8,64,64,0xff000000)]*400)
        started=time.monotonic()
        self.assertEqual(resizer.scale_cursor_file(raw,128),raw)
        self.assertLess(time.monotonic()-started,1)

    def test_skipped_cursor_keeps_the_rest_and_the_cache(self):
        source=self.tmp/"source"
        self.huge(source/"watch")
        (source/"left_ptr").write_bytes(xcursor([(24,24,24,0xff000000)]))
        (source/"folder").mkdir()
        icons=self.tmp/"icons"
        with patch.object(app,"ICONS",icons), patch.object(app,"base_theme",return_value=source):
            name=app.create_theme("#AABBCC")
            self.assertEqual([p.name for p in (icons/name/"cursors").iterdir()],["left_ptr"])
            with patch.object(app,"convert_cursors") as convert:
                app.create_theme("#AABBCC")
                convert.assert_not_called()
            resizer.sized_theme(name,48,icons,(icons,))

    def test_theme_total_is_limited(self):
        source,out=self.tmp/"source",self.tmp/"out"
        source.mkdir(); out.mkdir()
        for name in "abc": (source/name).write_bytes(b"x"*10)
        with patch.object(resizer,"MAX_THEME_BYTES",25):
            self.assertEqual(resizer.convert_cursors(source,out,bytes),["c"])

    def test_bridge_samples_only_a_reasonable_image(self):
        path=self.tmp/"arrow"
        path.write_bytes(xcursor([(24,24,24,0xff112233),(48,48,48,0xff445566),(900,900,900,0xff778899)]))
        with patch.object(bridge,"cursor_file",return_value=str(path)):
            self.assertEqual(bridge.cursor_colors(),("#445566","#445566"))
            for raw in (b"",b"Xcur",path.read_bytes()[:5000],xcursor([(24,500,500,1)],repeat=4000)):
                path.write_bytes(raw)
                self.assertIsNone(bridge.cursor_colors())
            self.huge(path)
            self.assertIsNone(bridge.cursor_colors())

    def test_bridge_search_ends_when_themes_inherit_each_other(self):
        names=["t%d"%n for n in range(40)]
        for name in names:
            (self.tmp/name).mkdir()
            (self.tmp/name/"index.theme").write_text("[Icon Theme]\nInherits="+",".join(names)+"\n")
        with patch.object(bridge,"icon_dirs",return_value=[str(self.tmp)]):
            started=time.monotonic()
            self.assertIsNone(bridge.cursor_file("t0"))
            self.assertLess(time.monotonic()-started,5)
            arrow=self.tmp/"t39/cursors/left_ptr"
            arrow.parent.mkdir()
            arrow.write_bytes(b"x")
            self.assertEqual(bridge.cursor_file("t0"),os.path.realpath(arrow))

if __name__=="__main__": unittest.main()

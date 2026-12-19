"""所有违规片段在临时目录内拼装，测试文件自身应能通过扫描。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, PngImagePlugin

from scripts import scan_sensitive as scan


class ScannerTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.word="内测"+"材料"
        self.addr=".".join(["192","0","2","8"])

    def test_rules(self):
        parts=["sk-"+"b"*30,"Bear"+"er "+"x"*22,
               "api_"+"key="+("q"*21),"tok"+"en: "+"z"*27,"sec"+"ret="+("s"*21),
               "ey"+"J"+"t"*20+"."+"a"*14+"."+"b"*20,
               "gh"+"p_"+"r"*30,"xo"+"xb-"+"n"*24,"AK"+"IA"+"B"*16,
               "-----BE"+"GIN RSA PRI"+"VATE KEY-----",
               self.addr, "abc"+"@"+"test"+".invalid",
               "X"+":\\"+"abc","/Us"+"ers/"+ "somebody","/ho"+"me/"+ "somebody","\\Us"+"ers\\"+"name",
               "Identity"+"File abc","Ho"+"st dev","."+"ssh/"+"config","ss"+"h abc"+"@dev"]
        for part in parts:
            with self.subTest(part=part):
                self.assertTrue(any(level=="error" for level,_,_ in scan.scan_line(part,[])))
        (self.root/"a").write_text("\n".join(parts),encoding="utf-8")
        (self.root/(self.word+".bin")).write_bytes(b"\x00\x01")
        result=scan.scan(self.root,[self.word])
        self.assertGreaterEqual(result["error"],len(parts)+1)
        self.assertNotIn(parts[0],str(result))

    def test_clean(self):
        text=" ".join(["127.0.0.1","0.0.0.0","abc"+"@example.org","noreply"+"@local.invalid",
                       "https:"+"//github.com","https:"+"//api.openai.com"])
        (self.root/"readme").write_text(text,encoding="utf8")
        for folder in scan.SKIP:
            (self.root/folder).mkdir()
            (self.root/folder/"a").write_text(self.addr)
        result=scan.scan(self.root)
        self.assertEqual((result["warn"],result["error"]),(0,0))

    def test_json(self):
        deny=self.root/"词表"
        deny.write_text("# 注释\nprivate"+"label\n",encoding="utf8")
        folder=self.root/"src"
        folder.mkdir()
        (folder/"test").write_text("PRIVATE"+"label\nhttps:"+"//unit.invalid/a")
        cmd=[sys.executable,scan.__file__,str(folder),"--json"]
        result=subprocess.run(cmd,env=dict(os.environ,SCAN_DENY_FILE=str(deny),PYTHONIOENCODING="utf-8"),
                              capture_output=True)
        self.assertEqual(result.returncode,1)
        data=json.loads(result.stdout)
        self.assertEqual([data["error"],data["warn"]],[1,1])

    def test_strip_images(self):
        im=Image.new("RGBA",(36,40),(255,40,79,115))
        meta=PngImagePlugin.PngInfo()
        meta.add_text("a",self.addr)
        meta.add_itxt("b",self.word,zip=True)
        meta.add_text("c",self.word,zip=True)
        im.save(self.root/"a.png",pnginfo=meta)
        exif=Image.Exif()
        exif[270]=self.addr
        im.convert("RGB").save(self.root/"a.jpg",exif=exif)
        im.save(self.root/"a.webp",exif=exif,xmp=self.addr.encode())
        def pixels():
            data={}
            for f in self.root.iterdir():
                with Image.open(f) as image:
                    data[f.name]=image.convert("RGBA").tobytes()
            return data
        before=pixels()
        results=scan.scan(self.root,[self.word])
        self.assertGreaterEqual(results["warn"],5)
        self.assertGreaterEqual(results["error"],5)
        result=scan.scan(self.root,strip=True)
        self.assertEqual(len(result["stripped"]),3)
        self.assertEqual(pixels(),before)
        self.assertEqual(scan.scan(self.root)["findings"],[])

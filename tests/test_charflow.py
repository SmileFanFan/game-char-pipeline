"""临时项目中的核心、命令行与真实本地 HTTP 服务测试。"""
import base64
import contextlib
import http.client
import io
import json
import os
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from charflow import cli, core, envfile, imagegen, matting, mockart, server


def png():
    data = io.BytesIO()
    Image.new("RGB", (22,31), "blue").save(data, "PNG")
    return data.getvalue()


class Fixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        env = patch.dict(os.environ, CHARFLOW_MOCK="1", MOCK_DELAY="0", MOCK_FAIL_RATE="0",
                         IMAGE_RETRIES="1", IMAGE_RATIO_HINT="1", IMAGE_CONCURRENCY="1",
                         IMAGE_API_KEY="", MATTE_ENGINE="color")
        env.start()
        self.addCleanup(env.stop)
        self.p = core.Project(self.root)
        self.style = {"project": {"name": "画册"}, "models": [{"id":"a","provider":"openai","model":"画笔"}],
                      "weapon_types": {"剑":"直刺"}}
        for kind in core.KINDS:
            self.style[kind] = dict(ratio="1:1" if kind=="head" else "3:4", default_model="a",
                                    template=kind+"{name}{pose}{style}{rules}{weapon_name}{attack}{head_hint}",
                                    style="水墨", rules="留白", transparent=kind!="real")
        self.p.save_style(self.style)
        self.poses = [dict(id="turn", kind="real", gender="女", name="回首", text="回身"),
                      dict(id="jump", kind="q", gender="通用", name="跃起", text="腾空")]
        self.p.save_poses(self.poses)
        self.c = self.p.save_char(dict(id="a", name="小云", gender="女", gender_desc="成年女子", appearance="长发",
                                      weapon_type="剑", outfit="长裙", palette="青绿、金", keep="剑，发带、长裙",
                                      head_hint="留出发簪", pose_real_id="turn", pose_q_text="蹲下"))

    def make(self, kind, **kw):
        spec = self.p.make_job("a", kind, **kw)
        path = self.p.reserve("a", kind)
        self.p.run_job(spec, path)
        return self.p.version_info(path)


class CoreTests(Fixture):
    def test_env(self):
        f = self.root/".env"
        f.write_text("# 注释\nVAR_A = '中#文' # 注释\nVAR_B=\"值=2\"\nVAR_C=x # 注释\nCHARFLOW_MOCK=0\n", encoding="utf8")
        envfile.load_env(f)
        self.assertEqual([os.environ[x] for x in ("VAR_A","VAR_B","VAR_C","CHARFLOW_MOCK")],["中#文","值=2","x","1"])
        with patch.dict(os.environ, CHARFLOW_MOCK="0"):
            self.assertIn("没有配置", envfile.mock_reason())

    def test_init(self):
        with patch.object(envfile,"ROOT",self.root):
            project = core.Project(self.root/"另一个")
            with self.assertRaises(ValueError):
                project.init()
            src = self.root/"templates"
            for name in ("style","poses","character"):
                core.write_json(src/(name+".json"),{"测试":1})
            project.init("blank")
            self.assertEqual(list((project.root/"characters").iterdir()),[])
            self.assertFalse((project.root/"character.json").exists())
            with self.assertRaises(ValueError):
                project.init("blank")

    def test_schema(self):
        c=self.p.save_char(dict(self.c, role=7, unknown="丢弃"))
        self.assertEqual(c["role"],"7")
        self.assertNotIn("unknown",c)
        self.assertFalse(core.check_char(c,self.style,self.poses))
        issues=core.check_char(dict(c,gender_desc="青年",keep="一,二",outfit=""),self.style,self.poses)
        self.assertEqual(len(issues),3)
        with self.assertRaises(ValueError):
            self.p.save_char(dict(c,weapon_type="棍"))
        self.assertEqual(next(f for f in core.fields({}) if f["key"]=="weapon_type")["type"],"input")

    def test_missing_actions(self):
        c = dict(self.c, pose_real_id="", pose_q_text="  ")
        self.assertEqual(core.check_char(c, self.style, self.poses), [
            "没有写实动作，提示词里会是（未选择动作）",
            "没有Q 版动作，提示词里会是（未选择动作）"])
        c.update(pose_real_text="转身", pose_q_id="jump")
        self.assertEqual(core.check_char(c, self.style, self.poses), [])

    def test_bindings(self):
        for changes in [dict(gender="男"), dict(pose_real_id="jump"), dict(pose_q_id="turn"), dict(id="../x")]:
            with self.assertRaises(ValueError):
                self.p.save_char(dict(self.c, **changes))
        self.p.save_char(dict(self.c,pose_q_id="jump"))
        with self.assertRaises(ValueError):
            self.p.save_poses(self.poses[:1])
        with self.assertRaises(ValueError):
            self.p.save_poses([dict(self.poses[0],gender="男"),self.poses[1]])

    def test_prompt(self):
        self.assertEqual(core.fill("{x}与{y}",{"x":"甲"}),"甲与{y}")
        for kind,pose in [("real","回身"),("q","蹲下"),("head","（未选择动作）")]:
            text,_=core.build_prompt(self.c,kind,self.style,self.poses,extra="云")
            self.assertEqual(text,kind+"小云"+pose+"水墨留白剑直刺\n头像特例（优先于通用构图）：留出发簪\n补充要求：云")
            self.style[kind].update(style_ref="style/sample.png", template_with_style_ref="参考{style}",ref_instruction="只借画法")
            self.assertEqual(core.build_prompt(self.c,kind,self.style,[] if kind=="head" else self.poses)[0],"参考水墨\n只借画法")
            self.assertIn("改袖",core.build_edit_prompt(self.c,"改袖",self.style,kind))
        self.style["q"]["edit_template"]="{name}调整{edit}"
        self.assertEqual(core.build_edit_prompt(self.c,"发饰",self.style,"q"),"小云调整发饰")
        self.assertEqual(core.choose_pose(self.c,"q",self.poses,"jump")["text"],"腾空")

    def test_versions(self):
        one=self.p.reserve("a","real")
        two=self.p.reserve("a","real")
        self.assertEqual(two.stem,"real_v2")
        two.write_bytes(png())
        self.p.release(two)
        self.p.pick("a","real",two.stem)
        sig=self.p.signature()
        self.p.trash("a",two.stem)
        self.assertFalse(self.p.picks("a")["real"])
        self.assertNotEqual(sig,self.p.signature())
        self.assertFalse(two.exists())
        self.assertTrue(list(self.p.output("a","trash").glob("real_v2*.png")))
        self.assertEqual(self.p.reserve("a","real").stem,"real_v3")
        self.p.release(one)

    def test_mock_images_and_snapshots(self):
        raw=base64.b64encode(png()).decode()
        sample=self.p.upload(raw)
        self.style["real"]["style_ref"]=sample
        self.p.save_style(self.style)
        for k in core.KINDS:
            v=self.make(k,prompt="手改",extra="云")
            self.assertEqual(v["char_snapshot"],self.c)
            self.assertEqual((v["mock"],v["provider"],v["model_id"]),(True,"mock","a"))
            self.assertEqual(v["alpha"],k!="real")
            self.assertEqual(self.p.version_info(self.root/v["file"])["alpha"],k!="real")
            self.assertTrue(v["prompt_edited"])
            self.assertIn("画面比例",v["prompt_sent"])
            self.assertEqual(v["size"],"1024x1024" if k=="head" else "900x1200")
            self.assertFalse(any(Path(x).is_absolute() or ".." in x for x in v["refs"]))
            self.assertEqual(v["refs"],[{"real":sample,"q":"output/a/real_v1.png","head":"output/a/q_v1.png"}[k]])
            self.p.pick("a",k,v["name"])
            adjusted=self.make(k,base=v["name"],edit="换颜色",mode="edit")
            self.assertEqual(adjusted["refs"],[v["file"]])
            self.assertEqual((adjusted["alpha"],adjusted["size"]),(v["alpha"],v["size"]))
            self.assertFalse(adjusted["prompt_edited"])
        self.p.pick("a","head","")
        self.assertFalse(self.p.picks("a")["head"])

    def test_weapon_priority(self):
        self.assertEqual(mockart.weapon_kind(dict(weapon_name="青玉折扇", weapon_type="枪")), "扇")
        self.assertEqual(mockart.weapon_kind(dict(weapon_name="落日", weapon_type="长弓")), "弓")
        for names in ("矛戈枪", "书图册卷", "笛箫杖", "索鞭"):
            self.assertEqual({mockart.weapon_kind(dict(weapon_name=n)) for n in names}, {names[-1]})
        self.assertEqual(mockart.weapon_kind({}), "法球")

    def test_art(self):
        job=self.p.make_job("a","real")
        a=mockart.draw(job,"real_v1",[])
        self.assertEqual(a.tobytes(),mockart.draw(job,"real_v1",[]).tobytes())
        self.assertNotEqual(a.tobytes(),mockart.draw(job,"real_v2",[]).tobytes())

    def test_color(self):
        src,dst=self.root/"in.png",self.root/"out.png"
        im=Image.new("RGB",(128,140),"white")
        draw=ImageDraw.Draw(im)
        draw.ellipse((45,10,85,50),"red")
        draw.rectangle((25,45,102,130),"red")
        draw.rectangle((50,66,80,110),"white")
        im.save(src)
        self.assertEqual(matting.matte(src,dst)["engine"],"color")
        with Image.open(dst) as result:
            self.assertEqual(result.getpixel((0,0))[3],0)
            self.assertEqual(result.getpixel((60,80)),(255,255,255,255))
        stamp=dst.stat().st_mtime_ns
        matting.matte(src,dst)
        self.assertEqual(dst.stat().st_mtime_ns,stamp)
        im=im.convert("RGBA")
        im.putalpha(88)
        im.save(src)
        os.utime(src,(time.time()+1,)*2)
        self.assertEqual(matting.matte(src,dst)["engine"],"already-transparent")
        self.assertEqual(src.read_bytes(),dst.read_bytes())

    def test_cli(self):
        def call(*args):
            with contextlib.redirect_stdout(io.StringIO()),patch.object(envfile,"load_env"):
                return cli.main(["--project",str(self.root),*args])
        self.assertEqual(call("check"),0)
        self.p.new("b")
        self.assertEqual(call("check","--char","b"),1)
        self.assertEqual(call("prompt","--char","a","--kind","q"),0)
        self.assertEqual(call("gen","--char","a","--kind","real","--mock"),0)
        self.assertEqual(call("pick","--char","a","real_v1"),0)
        self.assertEqual(call("unpick","--char","a","--kind","real"),0)
        self.assertEqual(call("edit","--char","a","--base","real_v1","--text","换发带","--mock"),0)
        self.assertEqual(call("list"),0)

    @patch("charflow.imagegen.requests.post")
    def test_payload(self,post):
        job=self.p.make_job("a","real")
        with self.assertRaisesRegex(ValueError,"没有配置"):
            imagegen.openai(job,"测试",[])
        job["_model"].update(api_key_env="CF_TEST",sizes={"3:4":"22x31"},quality="high",transparent_param=True,extra={"例":1})
        job["_transparent"]=True
        post.return_value=Mock(status_code=200)
        post.return_value.json.return_value={"data":[{"b64_json":base64.b64encode(png()).decode()}]}
        pic=self.root/"a.png"
        pic.write_bytes(png())
        with patch.dict(os.environ,CF_TEST="临时值"):
            for refs in ([],[pic],[pic,pic]):
                imagegen.openai(job,"测试",refs)
                kwargs=post.call_args.kwargs
                body=kwargs["data" if refs else "json"]
                self.assertEqual([body["size"],body["background"],body["例"]],["22x31","transparent",1])
                if refs:
                    self.assertEqual(kwargs["files"][0][0],"image" if len(refs)==1 else "image[]")

    @patch("charflow.imagegen.time.sleep")
    @patch("charflow.imagegen.requests.post")
    def test_retry(self,post,sleep):
        job=self.p.make_job("a","real")
        job["mock"]=False
        with patch.dict(os.environ,IMAGE_API_KEY="测试",IMAGE_RETRIES="3"):
            post.side_effect=[Mock(status_code=429), Mock(status_code=502), imagegen.requests.ConnectionError(), Mock(status_code=400)]
            with self.assertRaisesRegex(ValueError,"400"):
                imagegen.generate(job,"real_v1",[])
            self.assertEqual([c.args[0] for c in sleep.call_args_list],[30,10,20])


class ApiTests(Fixture):
    def setUp(self):
        super().setUp()
        self.http=server.Server(("127.0.0.1",0),self.p)
        thread=threading.Thread(target=self.http.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)

    def request(self,path,body=None,status=200,raw=False):
        conn=http.client.HTTPConnection(*self.http.server_address,timeout=15)
        try:
            conn.request("GET" if body is None else "POST",path,None if body is None else json.dumps(body))
            response=conn.getresponse()
            data=response.read()
            self.assertEqual(response.status,status,data[:200])
            return data if raw else json.loads(data)
        finally:
            conn.close()

    def wait(self,key,status="ok"):
        for _ in range(300):
            j=next(x for x in self.request("/api/jobs")["jobs"] if x["id"]==key)
            if j["status"] not in server.ACTIVE:
                self.assertEqual(j["status"],status,j)
                return j
            time.sleep(.05)
        self.fail("队列等待超时")

    def test_minimal_edit(self):
        cid = "04-baize"
        self.p.new(cid, "白泽", copy_from="a")
        base = self.p.output(cid, "real_v4.png")
        base.parent.mkdir(parents=True, exist_ok=True)
        base.write_bytes(png())
        body = dict(cid=cid, kind="real", mode="edit", base="real_v4", edit="把长卷换成折扇", count=1)
        with patch.object(self.p, "save_char", side_effect=AssertionError("不应保存角色")):
            for params in (body, dict(body, unknown="扩展数据")):
                result = self.request("/api/generate", params)
                self.assertIsNone(result["char"])
                job = self.wait(result["submitted"][0])
                meta = core.read_json(self.p.output(cid, job["name"]+".png.json"))
                self.assertEqual((meta["model_id"], meta["base"], meta["edit"]), ("a", "real_v4", body["edit"]))
        raw = json.dumps(body, ensure_ascii=False)
        for encoding in ("utf-8", "gb18030"):
            self.assertEqual(server.read_body(raw.encode(encoding)), body)

    def test_error_details(self):
        key = "模拟凭据" + "x"*20
        token = "y"*23
        failure = RuntimeError("合成异常 " + key + " Bearer " + token)
        with patch.dict(os.environ, IMAGE_API_KEY=key), patch.object(self.p,"make_job",side_effect=failure), \
                contextlib.redirect_stderr(io.StringIO()) as log:
            msg = self.request("/api/generate", dict(cid="a",kind="real"), 400)["error"]
        self.assertIn("操作失败（RuntimeError：合成异常", msg)
        self.assertIn("Traceback", log.getvalue())
        for secret in (key, token):
            self.assertNotIn(secret, msg + log.getvalue())

    def test_chain(self):
        self.request("/api/char/new",dict(id="b",name="小雨",origin="云"))
        self.assertTrue(self.request("/api/state")["mock"])
        for k in core.KINDS:
            data=self.request("/api/generate",dict(cid="b",kind=k))
            result=self.wait(data["submitted"][0])
            self.request("/api/pick",dict(cid="b",kind=k,name=result["name"]))
        data=self.request("/api/generate",dict(cid="b",kind="head",mode="edit",base="head_v1",edit="改发色"))
        self.wait(data["submitted"][0])
        c=self.request("/api/state")["chars"][1]
        self.assertEqual(c["picks"],{k:k+"_v1" for k in core.KINDS})
        self.assertEqual(len(c["versions"]),4)
        self.assertEqual(c["versions"][0]["char_snapshot"]["name"],"小雨")
        self.assertEqual(self.request("/api/matte",dict(cid="b",name="head_v1"))["engine"],"already-transparent")
        data=self.request("/api/download/picks",raw=True)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertEqual(set(archive.namelist()),{k+"/b_"+k+"_v1.png" for k in core.KINDS})
        self.request("/api/trash",dict(cid="b",name="head_v1"))
        self.assertFalse(self.request("/api/state")["chars"][1]["picks"]["head"])

    def test_paths_uploads(self):
        for path in ("../style.json","%2e%2e/poses.json","output/.hidden.png","/a","output/..%5Cstyle.json","style.json"):
            self.assertIn("error",self.request("/files/"+path,status=400))
        self.request("/api/style/upload",dict(data="aaaa"),400)
        data=base64.b64encode(png()).decode()
        info=self.request("/api/style/upload",dict(name="a.png",data=data))
        self.assertEqual(self.request("/files/"+info["file"]+"?v=1",raw=True),png())
        self.poses[0]["upload"]=dict(name="图",data=data)
        saved=self.request("/api/poses/save",dict(poses=self.poses))
        self.assertTrue(saved["poses"][0]["reference"].startswith("pose-refs/"))
        self.request("/api/generate",dict(cid="a",kind="real",count=5),400)
        self.request("/api/generate",dict(cid="a",kind="q"),400)

    def test_queue(self):
        gate=threading.Event()
        self.http.jobs.pool.submit(gate.wait,10)
        try:
            data=self.request("/api/generate",dict(cid="a",kind="real",count=2))
            first,second=data["submitted"]
            self.request("/api/jobs/cancel",dict(id=second))
            self.wait(second,"cancelled")
            with patch.dict(os.environ,MOCK_FAIL_RATE="1"):
                gate.set()
                self.assertEqual(self.wait(first,"fail")["attempt"],2)
        finally:
            gate.set()
        records=self.request("/api/jobs/retry",dict(id=first))
        self.wait(records["jobs"][0]["id"])
        self.assertEqual(self.request("/api/jobs/clear",{})["jobs"],[])

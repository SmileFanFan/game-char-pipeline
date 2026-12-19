"""在同一个项目目录中检查、生成、调整和定稿。"""
import sys

if __package__:
    from . import core, envfile, matting
    from .server import error_text
else:
    import core
    import envfile
    import matting
    from server import error_text


def arguments(argv):
    parser = envfile.Parser(description="立绘流水线批量工具")
    parser.add_argument("--project", help="项目目录")
    commands = parser.add_subparsers(dest="cmd", required=True)
    for cmd, label in (("init", "初始化"), ("list", "角色列表"), ("check", "检查设定"),
                       ("prompt", "预览提示词"), ("gen", "生成"), ("edit", "调整"),
                       ("pick", "选定或定稿"), ("unpick", "取消定稿"), ("matte", "抠图")):
        sub = commands.add_parser(cmd, help=label)
        if cmd == "init":
            sub.add_argument("--from", dest="source", choices=["blank", "shanhai"], default="shanhai")
        if cmd not in ("init", "list"):
            sub.add_argument("--char", required=cmd != "check", help="角色标识")
        if cmd in ("prompt", "gen", "unpick"):
            sub.add_argument("--kind", choices=list(core.KINDS), required=True, help="立绘类型")
        if cmd in ("prompt", "gen"):
            sub.add_argument("--pose", help="指定动作")
            sub.add_argument("--extra", default="", help="补充要求")
        if cmd == "gen":
            sub.add_argument("--n", type=int, choices=range(1,5), default=1, help="张数")
            sub.add_argument("--source", help="参考版本")
        if cmd in ("edit", "gen"):
            sub.add_argument("--model", help="模型标识")
            sub.add_argument("--mock", action="store_true", help="演示模式")
        if cmd == "edit":
            sub.add_argument("--base", required=True, help="底图版本")
            sub.add_argument("--text", required=True, help="修改说明")
        if cmd in ("pick", "matte"):
            sub.add_argument("version", help="版本名")
    return parser.parse_args(argv)


def main(argv=None):
    envfile.load_env()
    a = arguments(argv)
    p = core.Project(a.project, getattr(a, "mock", False))
    if a.cmd == "init":
        p.init(a.source)
        print("已初始化", p.root)
        return 0
    style = p.style()
    if a.cmd == "list":
        for c in p.chars():
            cid = c["id"]
            picks = p.picks(cid)
            versions = p.versions(cid)
            print(cid, c.get("name", ""), "共", len(versions), "版",
                  " · ".join(label + " " + (picks.get(k) or "未定") for k,label in core.KINDS.items()))
    elif a.cmd == "check":
        failed = False
        for c in [p.char(a.char)] if a.char else p.chars():
            errors = core.check_char(c, style, p.poses())
            failed |= bool(errors)
            print(c["id"], "；".join(errors) or "检查通过")
        return int(failed)
    elif a.cmd == "prompt":
        print(core.build_prompt(p.char(a.char), a.kind, style, p.poses(), a.pose, a.extra)[0])
    elif a.cmd in ("edit", "gen"):
        if a.cmd == "gen":
            job = p.make_job(a.char, a.kind, a.model, a.pose, a.extra, source=a.source)
        else:
            job = p.make_job(a.char, core.version_kind(a.base), a.model, mode="edit", base=a.base, edit=a.text)
        if job["mock"]:
            print("演示模式 · " + (p.reason or "已选择演示模型"), file=sys.stderr)
        for _ in range(getattr(a, "n", 1)):
            print(p.run_job(job, p.reserve(a.char, job["kind"])))
    elif a.cmd == "pick":
        p.pick(a.char, core.version_kind(a.version), a.version)
        print("已选定", a.version)
    elif a.cmd == "unpick":
        p.pick(a.char, a.kind, "")
        print("已取消", core.KINDS[a.kind])
    elif a.cmd == "matte":
        src = p.original(a.char, a.version)
        result = matting.matte(src, p.output(a.char, "matte/" + src.name))
        print(result["file"], result["engine"], result["seconds"], "秒")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        sys.exit(error_text(exc))

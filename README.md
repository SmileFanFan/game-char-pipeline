# game-char-pipeline · 游戏角色立绘流水线

让 AI 给你的游戏批量画出**画风统一**的角色：全局风格 + 画风样张 + 标准化角色设定 + 动作库，按「**写实立绘 → 选定 → Q 版战斗立绘 → 头像 → 定稿**」三段出图，每一次生成都存成版本，可以回退、对比、基于底图局部调整。

包里有两样东西：

- **`SKILL.md`**：一份 AI 技能（Skill）。装进 Claude Code、Codex 等支持 Skill 的 AI 助手后，它就知道怎么帮你写全局风格、角色设定、动作库，怎么判断一张图该重画还是局部修。
- **`charflow`**：一个本地网页工具，管理角色设定、动作库、全局风格和所有出图版本。接 OpenAI 兼容的图片接口；没有接口也能用 **mock 演示模式**跑通全流程，不花一分钱。

> 这套流程来自一个真实项目：一个人加 AI，三周画完 104 个山海经异兽拟人角色。`examples/shanhai/` 里是其中三个角色（白漪、赤羽、烛阴）的设定和定稿。

## 效果

![立绘工具：角色页](docs/images/overview.png)

![一个角色的三段：写实 → Q 版 → 头像](docs/images/pipeline.png)

![版本卡：选定、定稿、调整、看提示词、载入设定](docs/images/versions.png)

## 目录

```
SKILL.md                  AI 技能：流程、写法、验收清单、踩坑记录
charflow/                 立绘工具（Python 标准库服务 + 原生网页）
templates/                空白模板：全局风格、角色设定、动作库
examples/shanhai/         示例项目：山海经异兽拟人，3 个角色带定稿图
docs/数据格式与接口.md     JSON 字段、提示词拼接规则、本地接口
scripts/scan_sensitive.py 发布前的脱敏扫描（密钥、IP、邮箱、绝对路径……）
tests/                    测试
```

## 安装

需要 Python 3.9 或更新版本。

```bash
git clone https://github.com/SmileFanFan/game-char-pipeline.git game-char-pipeline
cd game-char-pipeline
pip install -r requirements.txt
```

依赖只有 Pillow 和 requests。

抠图默认用内置的「纯色底去背」算法，不用装别的。想要更干净的发丝边缘，可以再装 rembg（第一次使用会自动下载模型，约 170 MB）：

```bash
pip install -r requirements-matting.txt
```

## 配置生图接口

复制一份配置文件，填上你的接口地址和密钥：

```bash
cp .env.example .env        # Windows：copy .env.example .env
```

```ini
IMAGE_API_BASE=https://api.openai.com/v1   # 任何 OpenAI 兼容的图片接口
IMAGE_API_KEY=你的密钥
IMAGE_MODEL=gpt-image-1
IMAGE_CONCURRENCY=2                         # 同时生成几张
```

- 工具调用的是 `/images/generations`（纯文字出图）和 `/images/edits`（带参考图出图）两个接口。
- 用别的模型或网关：在「全局风格 → 模型」里加一条，填模型名；需要不同的地址和密钥时，用 `base_url_env` / `api_key_env` 指向别的环境变量。
- `.env` 已在 `.gitignore` 里，不会被提交。**不要把密钥写进 style.json。**
- **没有配置 `IMAGE_API_KEY` 时，工具自动进入 mock 演示模式**：出带「演示」印章的占位图，不联网、不花钱。也可以用 `--mock` 强制开启。

## 启动

```bash
python charflow/server.py --open
```

Windows 可以直接双击 `start.bat`，macOS / Linux 运行 `./start.sh`。浏览器会打开 http://127.0.0.1:8770/ 。

- 第一次启动会把 `examples/shanhai/` 复制到 `workspace/`，你的所有修改和出图都在 `workspace/` 里（不进 git）。
- 从空白项目开始：`python charflow/server.py --init blank --project my-game`。
- 服务只监听本机。窗口关掉，正在生成的任务会中断，已出好的图不受影响。

## 用起来是什么样

1. **全局风格**页：写画风、构图规则、提示词模板，挂上画风样张。
2. **动作库**页：写实动作和 Q 版动作，按性别、武器分类。
3. **角色**页：
   - 填角色设定（页面顶部的流程条会告诉你下一步该做什么）；
   - 「生成写实立绘」选动作和模型、看实时拼好的提示词，一次出 1～4 张；
   - 在版本卡上点「选定」→「生成 Q 版 →」→「设为定稿」→「做头像 →」→「设为头像定稿」；
   - 哪里不对，点「调整」写一句修改说明，基于这张图出新版本；
   - 每张卡都能看当时发出去的提示词，能把当时的设定「载入」回编辑区，删除会进回收站。
4. 需要透明底：版本卡上点「抠图」。

命令行（适合让 AI 助手批量操作）：

```bash
python charflow/cli.py list
python charflow/cli.py check                                   # 检查角色设定
python charflow/cli.py prompt --char 01-jiuweihu --kind q      # 看拼好的提示词
python charflow/cli.py gen --char 01-jiuweihu --kind real --n 2 --mock
python charflow/cli.py pick --char 01-jiuweihu real_v13
```

## 把 Skill 装进 AI 助手

Skill 就是这个仓库根目录的 `SKILL.md`。把**整个仓库文件夹**放到 AI 助手读取 Skill 的目录里（这样它也能找到模板、示例和工具）。

### Claude Code

- 个人使用（所有项目可用）：放到 `~/.claude/skills/game-char-pipeline/`
  - Windows：`%USERPROFILE%\.claude\skills\game-char-pipeline\`
- 只给某个项目用：放到该项目的 `.claude/skills/game-char-pipeline/`

```bash
git clone https://github.com/SmileFanFan/game-char-pipeline.git ~/.claude/skills/game-char-pipeline
```

重新打开 Claude Code 后，直接说「用 game-char-pipeline 帮我设计 5 个武侠角色」，或输入 `/game-char-pipeline`。

### Codex

- 个人使用：放到 `~/.agents/skills/game-char-pipeline/`
  - Windows：`%USERPROFILE%\.agents\skills\game-char-pipeline\`
- 只给某个仓库用：放到仓库里的 `.agents/skills/game-char-pipeline/`

```bash
git clone https://github.com/SmileFanFan/game-char-pipeline.git ~/.agents/skills/game-char-pipeline
```

重启 Codex 后，任务描述和 Skill 对得上时它会自动使用；也可以输入 `$game-char-pipeline` 点名，或用 `/skills` 查看。

### 其他 AI 工具

不支持 Skill 的工具，把 `SKILL.md` 的内容贴进对话或系统提示词即可。

## 常见问题

**mock 模式出来的图是什么？** 按角色主色画的占位图，带「MOCK」和「演示」印章，只用来熟悉流程，不代表真实出图效果。

**透明底怎么来？** 接口支持透明背景参数（模型条目里 `transparent_param: true`）时直接出透明图；不支持就在版本卡上点「抠图」。

**生成失败了？** 生成队列里点「重试」。限流（429）和服务端错误会自动退避重试；密钥或参数错误会直接显示中文报错。

**能多人一起用吗？** 这个版本只做单机。

## 发布前自查

```bash
python scripts/scan_sensitive.py --deny-file ../my-denylist.txt
```

扫描密钥、令牌、IP、邮箱、绝对路径、ssh 配置和图片元数据；`--deny-file` 里放你自己不想公开的词（项目代号、服务器名等），这个文件不要放进仓库。

## 许可证

代码、`SKILL.md`、模板、文档，以及 `examples/shanhai/` 和 `docs/images/` 里的示例图片，都按 [MIT](LICENSE) 发布。

# -*- coding: utf-8 -*-
"""
情绪漂流瓶 · 单人倾诉版（计算机导论加分作业）
运行： streamlit run app.py
主线： 输入心情 → 投放漂流瓶动画 → 通义千问生成治愈短句 → 纸条展示 + 治愈音乐
边界： 单人使用，不做陌生人互传 / 捞瓶子，不做数据持久化

页面分区：
  上半边 = 顶部横幅（图二：海边星形玻璃漂流瓶，assets/IMG_20261122_130950.jpg）
  下半边 = 左右两栏
    左栏 = 写下心情 + 投放漂流瓶
    右栏 = 「🕊️ 海风捎来的回信」+ 图一（海鸥掠过海面）+ 回信纸条 + 音乐

交互时序：
  点击投放 → 写入动画占位容器（浏览器立刻开始播 CSS 动画）
           → 等待通义千问返回（动画在浏览器里继续漂，不依赖后端）
           → 清空动画容器（动画结束）→ 显示纸条 + 响起音乐
"""
import base64
import html
import os
import random
import re
import time
from pathlib import Path

import requests
import streamlit as st

st.set_page_config(page_title="情绪漂流瓶", page_icon="🧴", layout="centered")

# ==================================================================
# 配置区：API Key 有三种填法，按优先级从高到低
#   ① 侧栏临时粘贴 —— 最省事，只存在本次浏览器会话，不写进任何文件
#   ② .streamlit/secrets.toml —— 一劳永逸；该文件已被 .gitignore 排除
#   ③ 环境变量 DASHSCOPE_API_KEY —— PowerShell: $env:DASHSCOPE_API_KEY="sk-..."
# ⚠️ 绝对不要把 Key 直接写进这份 .py，交作业时等于把账号一起交出去
# ==================================================================


def read_secret_key():
    """读取 secrets.toml；兼容不同启动目录，文件不存在时安静返回空字符串。"""
    try:
        val = (st.secrets.get("DASHSCOPE_API_KEY") or "").strip()
        if val:
            return val
    except Exception:
        pass
    # 兜底：按脚本所在目录定位，换电脑 / 换工作目录后也照样能读到配置
    try:
        import tomllib
        path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), ".streamlit", "secrets.toml"
        )
        with open(path, "rb") as f:
            return (tomllib.load(f).get("DASHSCOPE_API_KEY") or "").strip()
    except Exception:
        return ""


# 默认模型：qwen-plus 响应快、价格低，实测可正常调用，适合课堂现场演示。
DEFAULT_MODEL = "qwen-plus"
API_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
DISCLAIMER = "本工具仅作文字慰藉，不能替代专业心理咨询。"

# ========== 给大模型的提示词（报告第 4 部分可直接复制这一段）==========
SYSTEM_PROMPT = (
    "你是一个温柔的情绪陪伴者。请先理解用户文字里的情绪，"
    "再写一段 60 字以内、温柔治愈的原创短句。\n"
    "只输出这一句短句本身：不要引用任何名言、不要标注作者、不要加标题、"
    "不要加解释、不要加免责声明（这些由程序统一添加）。\n"
    "不要使用影视剧台词、网络烂梗，不要说教、不要给建议。\n"
    "用中文输出，语气克制平实。"
)

# ========== 人工核对过的公有领域名言库 ==========
# 实测教训：让模型自己引用名言时，它曾把网络流行语错标成「海明威《老人与海》」，
# 属于典型的张冠李戴。改由本地语录库提供，作者与篇名 100% 可查。
QUOTES = [
    ("回首向来萧瑟处，归去，也无风雨也无晴。", "苏轼", "定风波·莫听穿林打叶声"),
    ("行到水穷处，坐看云起时。", "王维", "终南别业"),
    ("人生如逆旅，我亦是行人。", "苏轼", "临江仙·送钱穆父"),
    ("山重水复疑无路，柳暗花明又一村。", "陆游", "游山西村"),
    ("悟已往之不谏，知来者之可追。", "陶渊明", "归去来兮辞"),
    ("长风破浪会有时，直挂云帆济沧海。", "李白", "行路难·其一"),
    ("沉舟侧畔千帆过，病树前头万木春。", "刘禹锡", "酬乐天扬州初逢席上见赠"),
    ("莫听穿林打叶声，何妨吟啸且徐行。", "苏轼", "定风波·莫听穿林打叶声"),
]


def attach_quote(reply, extra_comfort=False):
    """在原创短句后附上带作者署名的名言，并统一补齐免责声明。

    extra_comfort=True 时触发彩蛋：判定写烦恼的人心情超级不好，
    额外补一句温柔的话（含英文，见 needs_extra_comfort）。
    """
    text = reply.replace(DISCLAIMER, "").strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    q, author, work = random.choice(QUOTES)
    parts = [text, "「{}」".format(q), "—— {}《{}》".format(author, work), CLOSER]
    if extra_comfort:
        parts.append(EGG)
    parts.append(DISCLAIMER)
    return "\n\n".join(parts)


# 结尾金句 + 心情超级不好时的彩蛋（程序固定拼接，不依赖模型自觉输出）
CLOSER = "✧ ⋆ ✧  让潮汐带走你的烦恼，从此山海辽阔，心事轻盈  ✧ ⋆ ✧"
EGG = (
    "🌷 亲爱的，也许今天真是糟透了，但请把问题交给时间，"
    "它会给与你答案。而你，亲爱的，深呼吸，"
    "Everything will be ok 🌷"
)

# 彩蛋判定：写了很长一段抱怨，或命中明显的负面情绪词
NEG_WORDS = (
    "崩溃", "绝望", "难受", "想哭", "哭泣", "眼泪", "痛苦", "撑不下去",
    "熬不过", "活不下去", "累死", "烦死", "抑郁", "焦虑", "失眠", "压力大",
    "孤单", "孤独", "破碎", "emo", "烂透了", "讨厌自己", "没意思", "喘不过气",
)
EGG_MIN_CHARS = 60   # 抱怨写到这个字数以上，基本就是真的很难受了


def needs_extra_comfort(text):
    t = (text or "").strip()
    return len(t) >= EGG_MIN_CHARS or any(w in t for w in NEG_WORDS)


DEMO_BODY = (
    "（演示模式：还没填 API Key，所以这是一条示例回信）\n\n"
    "海不会替你把石头搬走，但它会陪着石头慢慢变圆。"
    "今天先允许自己不那么用力，就够了。"
)


# ==================================================================
# 大模型调用（OpenAI 兼容接口）
# ==================================================================
def ask_qwen(user_text, api_key, model):
    """调用通义千问；没配 Key 时返回示例文案，保证页面永远能跑通。"""
    comfort = needs_extra_comfort(user_text)   # 彩蛋判定在调用前做，报错分支也不丢
    if not api_key:
        return attach_quote(DEMO_BODY, comfort)
    headers = {
        "Authorization": "Bearer " + api_key,
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_text},
        ],
        "temperature": 0.8,
    }
    resp = requests.post(API_URL, headers=headers, json=payload, timeout=60)
    if resp.status_code != 200:
        return explain_http_error(resp)
    text = resp.json()["choices"][0]["message"]["content"].strip()
    return attach_quote(text, comfort)


def explain_http_error(resp):
    """把常见 HTTP 错误翻译成人话，方便整段贴给豆包排错。"""
    code, body = resp.status_code, resp.text[:220]
    if code in (401, 403):
        hint = (
            "Key 无效、地域不匹配，或免费额度已用尽。请核对："
            "① 华北 2（北京）地域的「通用」API Key；② 免费额度页面余额。"
        )
    elif code in (400, 404):
        hint = (
            "模型名可能不对，或该模型没有可用额度。"
            "去控制台「免费额度」页面复制准确的模型名，填到左侧「模型名」里。"
        )
    else:
        hint = "服务端返回异常，把下面这段原样贴给豆包让它修。"
    return "瓶子暂时没等到回信（HTTP {}）\n\n{}\n\n原始返回：{}".format(code, hint, body)


def render_reply(text):
    """只把「—— 作者《作品》」这种署名行渲染成浅色小字，正文破折号不受影响。

    结尾金句（✧ 开头）和彩蛋（🌷 开头）各自渲染成专门的装饰样式，
    彩蛋行用花体英文风格字体，让 everything will be ok 好看一点。
    """
    escaped = html.escape(text)
    escaped = re.sub(
        r"(?m)^(——[^\n]*《[^\n]*》[^\n]*)$",
        r'<span class="quote-by">\1</span>',
        escaped,
    )
    escaped = re.sub(
        r"(?m)^(✧[^\n]*)$",
        r'<span class="closer-line">\1</span>',
        escaped,
    )
    escaped = re.sub(
        r"(?m)^(🌷[^\n]*)$",
        r'<span class="egg-line">\1</span>',
        escaped,
    )
    return escaped


# ==================================================================
# 本地资源：图片 + 音乐
# 全部按 __file__ 所在目录定位，换电脑只要 assets 文件夹一起带上就能用。
#   图二 IMG_20261122_130950.jpg → 页面「上半边」顶部横幅
#   图一 IMG_20261122_131035.jpg → 「海风捎来回信」那半边
# ==================================================================
ASSET_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")


def load_media(filename, mime):
    """读本地媒体文件为 base64 data URI；文件不存在时返回空串（页面自动降级，不报错）。"""
    try:
        with open(os.path.join(ASSET_DIR, filename), "rb") as f:
            return "data:" + mime + ";base64," + base64.b64encode(f.read()).decode("ascii")
    except Exception:
        return ""


BANNER_IMG = load_media("IMG_20261122_130950.jpg", "image/jpeg")   # 图二 · 上半边
REPLY_IMG = load_media("IMG_20261122_131035.jpg", "image/jpeg")    # 图一 · 回信那半边
BG_IMG = load_media("bg_city.jpg", "image/jpeg")                   # 全站背景 · 山顶望城

# ---- 音乐 ----
# 为什么用本地文件而不是直接拉网易云歌单：
#   1. 网易云没有面向个人开发者的公开歌单 API（第三方 API 需自建 Node 服务 + Cookie）；
#   2. 官方外链播放器有 X-Frame-Options / CSP 限制，localhost 等站点常被拒绝嵌入；
#   3. 浏览器禁止无用户手势的自动有声播放，版权 / VIP 曲目外链还会变灰。
# 所以：把自己歌单里已有的、可合法本地播放的音频放进 assets/music/ 最稳。
# 项目自带一段程序合成的示例轻音（无版权问题），不放任何文件也能立刻听到效果。
MUSIC_DIR = os.path.join(ASSET_DIR, "music")
DEMO_TRACK = "_demo_sea_breeze.wav"
MUSIC_EXTS = (".mp3", ".wav", ".m4a", ".ogg")
AUDIO_FORMATS = {
    ".mp3": "audio/mpeg", ".wav": "audio/wav",
    ".m4a": "audio/mp4", ".ogg": "audio/ogg",
}
MIN_ANIM_SECONDS = 2.2   # 动画至少播这么久，避免 AI 回得太快一闪而过


def list_music():
    """列出可用曲目；只要用户放了自己的音乐，就优先只用用户音乐。"""
    try:
        files = sorted(
            str(p) for p in Path(MUSIC_DIR).iterdir()
            if p.suffix.lower() in MUSIC_EXTS
        )
    except Exception:
        return []
    own = [f for f in files if Path(f).name != DEMO_TRACK]
    return own if own else files


def normalize_playlist_url(text):
    """把侧栏填的歌单链接 / 纯数字 ID 规整成可打开的 https 地址。"""
    t = (text or "").strip()
    if not t:
        return ""
    if t.isdigit():
        return "https://music.163.com/playlist?id=" + t
    if t.startswith("http"):
        return t
    return "https://" + t.lstrip("/")


def parse_playlist_id(url):
    """从网易云歌单链接里抠出数字 ID，供可选的外链播放器使用。"""
    m = re.search(r"(?:id=|/playlist/)(\d{5,})", url or "")
    return m.group(1) if m else ""


# ==================================================================
# 等待动画：点击时写入占位容器，AI 返回后清空容器 → 动画精确结束。
# 原理：st.empty() 写入时会立刻把这一帧推送到浏览器，之后脚本虽被
#       requests 阻塞，但 CSS 动画由浏览器自己渲染，会一直漂到清空为止。
# ==================================================================
BOTTLE_ANIM = """
<div class="bottle-anim">
  <div class="anim-sea">
    <div class="anim-wave"></div>
    <div class="anim-bottle">🧴</div>
  </div>
  <div class="anim-text">瓶子缓缓漂向深海，请耐心等待海风捎来回信……</div>
</div>
"""


def render_music(playlist_url, try_embed):
    """回信出现时响起音乐；没有本地曲目时给网易云歌单入口作兜底。"""
    track = st.session_state.get("current_track", "")
    if track and os.path.exists(track):
        with open(track, "rb") as f:
            data = f.read()
        st.audio(data, format=AUDIO_FORMATS.get(Path(track).suffix.lower(), "audio/mpeg"),
                 autoplay=True, loop=False)
        if Path(track).name == DEMO_TRACK:
            st.caption("🎵 正在播放：内置示例轻音（把自己的 mp3 放进 assets/music/ 就会换成你的歌）")
        else:
            st.caption("🎵 正在播放：" + Path(track).stem + "（若没自动响，点一下播放键）")
    elif playlist_url:
        st.link_button("🎵 打开我的治愈歌单", playlist_url)
        st.caption("网易云歌单无法在网页里自动播放，点按钮去网易云听；或把 mp3 放进 assets/music/。")
    else:
        st.caption("想让回信时响起音乐？把 mp3 放进 assets/music/ 即可。")

    # 可选：尝试网易云官方外链播放器。默认关闭，因为它常被跨域策略拦截，
    # 课堂演示不要依赖它；本地 mp3 才是稳的。
    if try_embed:
        pid = parse_playlist_id(playlist_url)
        if pid:
            st.iframe(
                "https://music.163.com/outchain/player?type=0&id={}&auto=0&height=90".format(pid),
                height=110,
            )
            st.caption("若这里空白，是网易云的 X-Frame-Options 跨域拦截，属正常现象；正式演示请用本地 mp3。")
        else:
            st.caption("先在侧栏填有效的网易云歌单链接，才能尝试嵌入播放器。")


# ==================================================================
# 侧栏：接入设置 / 运行状态 / 治愈音乐 / 本次会话投放记录
# ==================================================================
with st.sidebar:
    st.subheader("接入设置")
    sidebar_key = st.text_input(
        "API Key（仅本次会话生效）",
        type="password",
        placeholder="sk-...",
        help="百炼控制台 → API Key → 创建「通用」Key，复制后粘贴到这里。不写入文件。",
    )
    model_name = st.text_input(
        "模型名",
        value=DEFAULT_MODEL,
        help="必须与控制台「免费额度」页面里有余量的模型名完全一致，否则可能产生按量费用。",
    )
    st.caption(
        "免费额度只限华北 2（北京）地域。记得在免费额度页面开启"
        "「用完即停」，否则额度耗尽后会自动转为按量计费。"
    )

    # 三级优先级：侧栏输入 > secrets.toml > 环境变量
    API_KEY = (
        (sidebar_key or "").strip()
        or read_secret_key()
        or os.getenv("DASHSCOPE_API_KEY", "").strip()
    )
    MODEL = (model_name or DEFAULT_MODEL).strip()

    st.divider()
    st.subheader("运行状态")
    st.write("Streamlit：正常运行")
    st.write("大模型：" + ("通义千问已接入 · " + MODEL if API_KEY else "演示模式（未填 Key）"))
    st.caption("名言取自本地校验的公有领域语录库，避免 AI 张冠李戴")
    st.caption("单人使用，不做陌生人互传 / 捞瓶子")

    st.divider()
    st.subheader("🎵 治愈音乐")
    playlist_input = st.text_input(
        "网易云歌单链接（可选）",
        placeholder="https://music.163.com/playlist?id=...",
        help="网易云「分享 → 复制链接」粘贴到这里，也可以直接填歌单数字 ID。",
    )
    try_embed = st.checkbox(
        "尝试嵌入网易云播放器",
        value=False,
        help="会被网易云跨域策略拦截，属实验功能；课堂演示请用本地 mp3。",
    )
    PLAYLIST_URL = normalize_playlist_url(playlist_input)
    music_files = list_music()
    own_count = len([f for f in music_files if Path(f).name != DEMO_TRACK])
    st.caption(
        "本地曲库：{} 首".format(own_count) if own_count
        else "目前用内置示例轻音；把自己的 mp3 放进 assets/music/ 即可换成你的歌"
    )

    st.divider()
    st.subheader("本次投放记录")
    if "history" not in st.session_state:
        st.session_state.history = []
    if not st.session_state.history:
        st.caption("还没有投放过漂流瓶")
    else:
        for i, item in enumerate(reversed(st.session_state.history[-5:]), 1):
            no = len(st.session_state.history) - i + 1
            with st.expander("第 {} 瓶 · {}".format(no, item["mood"][:12])):
                st.write("**烦恼：** " + item["mood"])
                st.write("**回信：** " + item["reply"])
        st.caption("仅保存在本次页面会话中，关闭页面即消失")


# ==================================================================
# 页面样式（全站照片背景 + 顶部横幅 + 左右两栏 + 投放视频动画 + 纸条回信）
# ==================================================================
# 背景图叠一层半透明白纱：照片做背景的同时保证正文可读
BG_CSS = (
    '.stApp { background: linear-gradient(rgba(255,253,248,.82), rgba(255,253,248,.82)), '
    'url("' + BG_IMG + '");'
    ' background-size: cover; background-position: center; background-attachment: fixed; }'
) if BG_IMG else ".stApp { background-color: #eaf4fa; }"

PAGE_CSS = """
    <style>
    /* 全站背景 */
    __BG_CSS__
    .block-container { max-width: 1000px; padding-top: 1.8rem; }
    h1 { text-align: center; color: #1b4f6b; }
    h3 { color: #1b4f6b; margin-top: 4px; }

    /* 上半边：图二作为横幅，标题叠在图上 */
    .banner {
        position: relative; height: 240px; border-radius: 18px; overflow: hidden;
        margin-bottom: 22px; background: linear-gradient(120deg, #7fb2d0, #2f6f96);
        box-shadow: 0 6px 22px rgba(24, 95, 165, .18);
    }
    .banner img { width: 100%; height: 100%; object-fit: cover; object-position: center 46%; display: block; }
    .banner::after {
        content: ""; position: absolute; inset: 0;
        background: linear-gradient(180deg, rgba(8, 42, 66, .10), rgba(8, 42, 66, .66));
    }
    .banner-text {
        position: absolute; inset: 0; z-index: 2; display: flex; flex-direction: column;
        align-items: center; justify-content: center; text-align: center;
        text-shadow: 0 2px 10px rgba(0, 0, 0, .5);
    }
    .banner-text .hero { color: #eaf6ff; letter-spacing: 8px; font-size: 20px; }
    .banner-text h1 { color: #fff; margin: 4px 0 6px; font-size: 34px; }
    .banner-text p { color: #eaf6ff; font-size: 14px; margin: 0; }

    /* 回信那半边的配图（图一） */
    .reply-photo {
        height: 145px; border-radius: 12px; overflow: hidden; margin: 2px 0 14px;
        box-shadow: 0 3px 12px rgba(24, 95, 165, .14);
    }
    .reply-photo img { width: 100%; height: 100%; object-fit: cover; object-position: center 55%; display: block; }

    /* 投放时的漂流瓶等待动画：纯 CSS，浏览器独立渲染 */
    .bottle-anim {
        border: 1px solid #d6e8f3; border-radius: 12px; background: #f3fafd;
        padding: 12px 14px 16px; margin: 2px 0 14px;
    }
    .anim-sea {
        position: relative; height: 76px; border-radius: 8px; overflow: hidden;
        background: linear-gradient(180deg, #cfe8f6 0%, #a8d3ea 55%, #7fb8da 100%);
    }
    .anim-wave {
        position: absolute; left: -30%; bottom: -18px; width: 160%; height: 38px;
        background: rgba(255, 255, 255, .32); border-radius: 50% 50% 0 0 / 70% 70% 0 0;
        animation: waveSway 2.6s ease-in-out infinite alternate;
    }
    @keyframes waveSway { from { transform: translateX(-8%); } to { transform: translateX(8%); } }
    .anim-bottle {
        position: absolute; bottom: 16px; font-size: 30px;
        animation: drift 2s linear infinite, bob 1.3s ease-in-out infinite alternate;
    }
    @keyframes drift {
        0%   { left: -40px; opacity: 0; }
        10%  { opacity: 1; }
        90%  { opacity: 1; }
        100% { left: 100%; opacity: 0; }
    }
    @keyframes bob {
        from { transform: translateY(0) rotate(-12deg); }
        to   { transform: translateY(-8px) rotate(10deg); }
    }
    .anim-text {
        text-align: center; color: #3b7799; font-size: 13px; margin-top: 10px;
        animation: pulse 1.6s ease-in-out infinite;
    }
    @keyframes pulse { 0%, 100% { opacity: .55; } 50% { opacity: 1; } }
    @media (prefers-reduced-motion: reduce) {
        .anim-bottle, .anim-wave, .anim-text { animation: none; }
    }

    /* 回信纸条 */
    .note {
        background: #fffdf6; border: 1px solid #e8e1cf; border-radius: 12px;
        padding: 20px 22px; color: #4a463c; line-height: 1.9; font-size: 15px;
        white-space: pre-wrap; box-shadow: 0 2px 10px rgba(24, 95, 165, .07);
    }
    .note.empty {
        color: #8aa0ac; text-align: center; font-size: 14px; line-height: 2;
        border-style: dashed; background: rgba(255, 255, 255, .55); box-shadow: none;
    }
    .quote-by { color: #8a8578; font-size: 12px; }

    /* 结尾金句（✧）与彩蛋（🌷）：居中、装饰感、花体英文 */
    .closer-line {
        display: block; text-align: center; color: #5b8fa8; font-size: 13px;
        letter-spacing: 2px; margin-top: 8px;
    }
    .egg-line {
        display: block; text-align: center; color: #c76b8f; font-size: 15px;
        margin-top: 10px; line-height: 1.8;
        font-family: "Segoe Script", "Brush Script MT", "Lucida Handwriting", cursive;
        text-shadow: 0 0 6px rgba(199, 107, 143, .25);
    }
    .stButton > button { border-radius: 24px; padding: 10px 22px; font-size: 15px; }
    </style>
    """.replace("__BG_CSS__", BG_CSS)
st.markdown(PAGE_CSS, unsafe_allow_html=True)


# ==================================================================
# 上半边：图二横幅 + 标题
# ==================================================================
banner_tag = '<img src="{}" alt="海边的星形漂流瓶">'.format(BANNER_IMG) if BANNER_IMG else ""
st.markdown(
    """
    <div class="banner">
      {}
      <div class="banner-text">
        <div class="hero">～ ～ ～</div>
        <h1>🧴 情绪漂流瓶</h1>
        <p>写下你的烦恼，让漂流瓶带走你的情绪</p>
      </div>
    </div>
    """.format(banner_tag),
    unsafe_allow_html=True,
)


# ==================================================================
# 下半边：左栏投放 / 右栏「海风捎来的回信」（图一在这一半边）
# ==================================================================
left, right = st.columns([1, 1], gap="large")

with left:
    st.markdown("### 🌊 把心情装进瓶子")
    mood = st.text_area(
        "此刻的心情 / 烦心事",
        height=190,
        placeholder="例如：今天小组作业又被队友放鸽子了，有点委屈……",
    )
    send = st.button("🧴 投放漂流瓶", type="primary")
    st.caption("单人倾诉工具：文字只交给 AI，不会发给任何其他用户。")

with right:
    st.markdown("### 🕊️ 海风捎来的回信")
    if REPLY_IMG:
        st.markdown(
            '<div class="reply-photo"><img src="{}" alt="海鸥掠过海面"></div>'.format(REPLY_IMG),
            unsafe_allow_html=True,
        )

    anim = st.empty()   # 动画占位容器：只在这一轮里出现，回信到达即清空

    if send:
        if not mood.strip():
            st.warning("先写点什么吧，瓶子还空着呢。")
        else:
            start = time.time()
            anim.markdown(BOTTLE_ANIM, unsafe_allow_html=True)   # ① 动画出现
            try:
                reply = ask_qwen(mood.strip(), API_KEY, MODEL)   # ② 等 AI（动画继续漂）
            except Exception as e:
                reply = (
                    "瓶子暂时没等到回信：" + str(e) + "\n\n"
                    "先检查网络；或把这段报错整段贴给豆包让它修。"
                )
            rest = MIN_ANIM_SECONDS - (time.time() - start)
            if rest > 0:
                time.sleep(rest)          # 保证动画完整播一轮，不会一闪而过
            anim.empty()                  # ③ 动画结束
            st.session_state.history.append({"mood": mood.strip(), "reply": reply})
            st.session_state.last_reply = reply
            pool = list_music()
            st.session_state.current_track = random.choice(pool) if pool else ""

    last_reply = st.session_state.get("last_reply")
    if last_reply:
        st.markdown(
            '<div class="note">' + render_reply(last_reply) + "</div>",
            unsafe_allow_html=True,
        )
        st.caption(DISCLAIMER)
        render_music(PLAYLIST_URL, try_embed)   # ④ 安慰话语出现的同时响起音乐
    else:
        st.markdown(
            '<div class="note empty">回信还没到。<br>在左边写下此刻的心情，把瓶子投进海里吧。</div>',
            unsafe_allow_html=True,
        )

# ==================================================================
# 页脚：素材来源声明
# ==================================================================
st.markdown(
    '<div style="text-align:center;color:#7d8b93;font-size:12px;margin-top:26px;">'
    "🕊️ 本页面中的图片与音乐素材均来自网络，仅用于课程作业展示，不作商业用途。"
    "</div>",
    unsafe_allow_html=True,
)

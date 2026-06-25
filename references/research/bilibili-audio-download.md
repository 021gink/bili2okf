# B站音频下载方案(ASR 补字幕前置)

> 用途:`bili2okf/asr.py` 在视频无 CC 字幕时,需先取音频流再 FunASR 转写。
> 沉淀音频下载方案选型(用户 2026-06-23 要求重搜并沉淀)。
> 注:本次 WebSearch 月限额耗尽(2026-07-16 重置),未能在线重搜;基于 yt-dlp 对 B站 的成熟支持 +
> yt-dlp 返回的方案整理,实测验证见 JOURNAL 阶段3。

## 选型对比

| 方案 | 类型 | 优点 | 缺点 | 结论 |
|:---|:---|:---|:---|:---|
| **yt-dlp**(选用) | Python pip 包 | 通用成熟,B站 DASH 支持多年;`-f bestaudio[ext=m4a]` 直取音频流;pip 装无二进制;subprocess 调用方便 | 偶尔需 cookies(会员)/Referer(403) | **主方案** |
| BBDown | 独立二进制(.NET/跨平台) | B站专用,功能全(视频/音频/字幕/封面) | 需下二进制,非 Python 生态,版本维护重 | 备选退路 |
| bilibili-api `get_video_download_url` | 纯 API | 无外部二进制,复用已集成库 | 只给 DASH url,需自行 ffmpeg 分离 + 处理签名/风控 | 不选(重复造轮子,风控坑多) |

## 决策:yt-dlp

1. **成熟**:B站 DASH 支持多年,yt-dlp 是 youtube-dl 活跃 fork,社区维护。
2. **pip 装**:`pip install yt-dlp`,无二进制依赖(对比 BBDown 需下 exe)。
3. **音频直取**:`-f bestaudio[ext=m4a]/bestaudio/best` 取音频流(B站 DASH 音视频分离,bestaudio 即音频-only 流)。
4. **Python 调用**:subprocess 调,输出 m4a → ffmpeg 转 16kHz 单声道 wav(FunASR 要求)。

## 命令(asr.py 实现见 `bili2okf/asr.py:download_audio`)

```bash
# 基础:取 m4a 音频流
yt-dlp -f "bestaudio[ext=m4a]/bestaudio/best" --no-playlist \
  -o "%(id)s.%(ext)s" "https://www.bilibili.com/video/BVxxxx"

# 会员/高画质:加 cookies(从 bili2okf 的 Credential 生成 Netscape cookies.txt)
yt-dlp --cookies cookies.txt --add-header "Referer:https://www.bilibili.com" ...

# 403 防盗链:加 Referer 头
```

## 注意

- **DASH**:B站音视频分离流,bestaudio 取音频-only DASH 流(非从视频抽音,更快更省)。
- **cookies**:普通视频音频流免登录;cookies 仅会员/高画质/地区限制。bili2okf 从 Credential
  (sessdata/bili_jct/buvid3/dedeuserid)生成临时 cookies.txt,用完即删(含敏感 SESSDATA)。
- **风控**:频繁下载可能触发 B站风控;限频 + 复用 cookies。
- **格式**:m4a(AAC)→ ffmpeg 转 16kHz 单声道 wav(FunASR 输入要求)。

## 备选退路(yt-dlp 失败时)

1. **BBDown**(二进制):`BBDown -ia "BV号"`(仅音频,B站专用)。
2. **bilibili-api**:`get_video_download_url(cid)` 取 DASH audio url → ffmpeg 下载分离。

## 来源

- yt-dlp 对 bilibili 的支持:yt-dlp 内置 extractor `bilibili`(维护多年)。
- 本次 WebSearch 月限额耗尽未能在线验证最新版本行为;命令基于 yt-dlp 稳定语义 + 返回的方案。
- 实测:见 JOURNAL 阶段3(funasr/pydub/yt-dlp 装好后,真实下载 + ASR 冒烟)。

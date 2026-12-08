"""获取英文 Modding 命名空间的页面，保留不可变原文以便校验和重建。"""
import hashlib
import json
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from .paths import workspace_root


SITE = "https://stardewvalleywiki.com"
REPO = "cristinakity/offline-stardew-valley-wiki"
PIN = "90c114057827d22c9b8229c3951656fb5cceb9d8"
EN_TREE = "f645f513a26bf159a25a48ec88699579ba028f8f"
MANIFEST_SHA256 = "34b248e64b00870b896e157eb0e6967ebf61fd21265309fa560834b6b3a70030"
MIRROR = f"https://github.com/{REPO}/tree/{PIN}/src/stardewvalleywiki.com"
LICENSE = "https://creativecommons.org/licenses/by-nc-sa/3.0/"


def cache_root(cache=None):
    return Path(cache or os.environ.get("MOD_FACTORY_WIKI_DIR") or workspace_root() / ".wiki-cache")


def download(url):
    request = Request(url, headers={"User-Agent": "ModFactoryWiki/1.0 (Stardew mod authoring; local documentation index)"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=35) as response:
                return response.read()
        except HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise
            delay = error.headers.get("Retry-After", "")
            if delay.isdigit() and int(delay) > 60:
                raise
            time.sleep(int(delay) if delay.isdigit() else 2 ** attempt)
        except (URLError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def atomic_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        name = Path(stream.name)
        try:
            stream.write(data)
        except BaseException:
            stream.close()
            name.unlink(missing_ok=True)
            raise
    try:
        os.replace(name, path)
    finally:
        name.unlink(missing_ok=True)


def mirror_manifest(cache):
    path = cache / ("mirror-" + PIN + ".json")
    if path.exists():
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() == MANIFEST_SHA256:
            return json.loads(data)

    def tree(sha, recursive=False):
        url = f"https://api.github.com/repos/{REPO}/git/trees/{sha}"
        result = json.loads(download(url + ("?recursive=1" if recursive else "")))
        if result["truncated"] or result["sha"] != sha:
            raise ValueError("镜像文件清单不完整，已停止同步。")
        return result["tree"]

    files = {}
    for row in tree(EN_TREE):
        name = row["path"]
        if not name.startswith("Modding_") or name.casefold().startswith("modding_talk_"):
            continue
        if row["type"] == "tree":
            for child in tree(row["sha"], recursive=True):
                if child["type"] == "blob" and child["path"].endswith(".html"):
                    files[name + "/" + child["path"]] = child["sha"]
        elif name.endswith(".html"):
            files[name] = row["sha"]
    data = json.dumps(files, sort_keys=True).encode()
    if hashlib.sha256(data).hexdigest() != MANIFEST_SHA256:
        raise ValueError("镜像清单与固定版本不符。此前的索引继续可用。")
    atomic_bytes(path, data)
    return files


def mirror_files(cache):
    def fetch(pair):
        filename, digest = pair
        path = cache / "blobs" / (digest + ".html")
        def matches(data):
            header = f"blob {len(data)}\0".encode()
            return hashlib.sha1(header + data).hexdigest() == digest
        if path.exists() and matches(path.read_bytes()):
            return filename, path
        url = f"https://raw.githubusercontent.com/{REPO}/{PIN}/src/stardewvalleywiki.com/{quote(filename)}"
        data = download(url)
        if not matches(data):
            raise ValueError(f"正文校验失败：{filename}")
        atomic_bytes(path, data)
        return filename, path

    with ThreadPoolExecutor(max_workers=4) as pool:
        yield from pool.map(fetch, sorted(mirror_manifest(cache).items()))


def official_pages(cache):
    def api(**params):
        query = urlencode({"action": "query", "format": "json", "formatversion": 2, **params})
        result = json.loads(download(SITE + "/mediawiki/api.php?" + query))
        if "error" in result:
            raise ValueError("Wiki API：" + result["error"]["info"])
        return result

    namespaces = api(meta="siteinfo", siprop="namespaces")["query"]["namespaces"]
    namespace = next((n["id"] for n in namespaces.values() if n.get("canonical") == "Modding" or n["name"] == "Modding"), None)
    if namespace is None:
        raise ValueError("官网未返回 Modding 命名空间。")
    continuation = {}
    while True:
        batch = api(generator="allpages", gapnamespace=namespace, gapfilterredir="nonredirects",
                    gaplimit=50, prop="info", **continuation)
        for page in batch["query"]["pages"]:
            title, revision = page["title"], page["lastrevid"]
            if not title.startswith("Modding:") or not isinstance(revision, int) or revision < 1:
                raise ValueError("官网返回了无效的页面或修订号。")
            path = cache / "official" / f"{revision}.json"
            parsed = None
            if path.is_file():
                try:
                    parsed = json.loads(path.read_bytes())
                except ValueError:
                    pass
            if (not isinstance(parsed, dict) or parsed.get("revid") != revision or parsed.get("title") != title
                    or not isinstance(parsed.get("text"), str)):
                parsed = api(action="parse", oldid=revision, prop="text|revid")["parse"]
                if parsed["revid"] != revision or parsed["title"] != title or not isinstance(parsed["text"], str):
                    raise ValueError(f"{title} 的正文与请求修订不符。")
                atomic_bytes(path, json.dumps(parsed, ensure_ascii=False).encode())
                time.sleep(0.25)
            yield title, revision, parsed["text"]
        if "continue" not in batch:
            break
        continuation = batch["continue"]

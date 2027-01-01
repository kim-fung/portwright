"""Libraries from vcpkg, Microsoft's C++ package manager."""

import json
import re

from .common import NOT_AN_APP, THIRD_PARTY, at, finding, script_lines

CHECKED = "1 January 2027"
# Ports whose "supports" line allowed Windows x64 but not Windows Arm64 on the date above.
WITHOUT_ARM64 = set("""
    3fd activemq-cpp aeron arrayfire asmtk audioengine avisynthplus azure-kinect-depth-engine bde binlog blitz blpapi boinc boost-coroutine boost-fiber
    breakpad c4core camport3 cctag chartdir chronoengine clblas clrng cocoyaxi cpuid cspice ctemplate cyclonedds directxsdk discord-game-sdk dpdk
    drekar-launch-process-cpp dxsdk-d3dx easyhook eathread f3d farmhash fbgemm ffnvcodec flash-runtime-extensions flint folly forge gamedev-framework
    gamenetworkingsockets gasol goldy gperftools gpgmm gtk gz-plugin gz-tools hesphoros-uniconv hexl hikogui hpx hyperscan ideep infoware intel-ipsec
    intel-mkl intelrdfpmathlib irsdkcpp isal jaeger-client-cpp jsonifier kenlm kfr kinectsdk1 kinectsdk2 knet krb5 lensfun level-zero lib3mf libcaer
    libcds libcopp libcred libfabric libgo libhsplasma liblas libmicrohttpd libosip2 libp7client libsoundio libu2f-server libvpl libxt lightningscanner
    llvm lwlog lzfse marble matplotplusplus mdl-sdk mdnsresponder mecab mesa mexce mhook microsoft-gacl minhook mmloader mnn mpir ms-gdkx msmpi muda
    mumps-solver munit ncnn networkdirect-sdk ngspice nmslib nss numkong nvrhi nvtt ocilib ois omniorb onednn opencc openpit openvr osgearth pbc physx
    pmdk polyhook2 popsift pulsar-client-cpp qwtw realsense2 rerun-sdk rkcommon robotraconteur robotraconteur-companion rsasynccpp rtc-benchmarksuite
    safetyhook sciter-js scotch serf shiftmedia-libgpg-error simd simdissdk simsimd slang-verilog sleef soqt spirv-llvm-translator spout2 stdgpu
    syntax-highlighting syscalls-cpp tinyorm tracy triton turbobase64 unicorn unrar usd v-hacd vc vectorclass vowpal-wabbit vst3sdk wampcc winpcap
    x-plane xbyak xnnpack yato zeroc-ice
""".split())
INSTALLS = re.compile(r"\bvcpkg(\.exe)?[\"']?\s+(.*\s)?install\s+(?P<names>[^|&;]+)", re.I)


def applies(expression, words=("windows", "arm", "arm64")) -> bool:
    """Whether a vcpkg platform expression, such as !(arm & windows), is true for Windows Arm64."""
    tokens, position = re.findall(r"[\w-]+|[!&|(),]", expression), 0

    def term():
        nonlocal position
        token = tokens[position]
        position += 1
        if token == "!":
            return not term()
        if token == "(":
            value = every()
            position += 1
            return value
        return token.lower() in words

    def every():
        nonlocal position
        value = term()
        while position < len(tokens) and tokens[position] in ("&", "|", ","):
            operator, position = tokens[position], position + 1
            other = term()
            value = value and other if operator == "&" else value or other
        return value

    try:
        return every()
    except (IndexError, RecursionError):
        return True


def vcpkg_findings(source, files) -> list[dict]:
    found = {}
    for path in [path for path in files if path.rsplit("/", 1)[-1] == "vcpkg.json" and not THIRD_PARTY.search(path) and not NOT_AN_APP.search(path)][:10]:
        text = source.read(path)
        try:
            items = json.loads(text).get("dependencies") or []
        except (ValueError, AttributeError):
            continue
        for item in items:
            name = item.get("name", "") if isinstance(item, dict) else item
            if name in WITHOUT_ARM64 and not (isinstance(item, dict) and (item.get("host") or not applies(str(item.get("platform") or "windows")))) and not any(file.endswith(f"/{name}/portfile.cmake") for file in source.files):
                found.setdefault(name, at(path, text, f'"{name}"'))
    for item in script_lines(source, files, INSTALLS):
        # The excerpt of a long line can begin after the command.
        line = source.read(item["path"]).splitlines()[item["line"] - 1]
        for word in INSTALLS.search(line)["names"].split():
            name = re.split(r"[:\[]", word.strip("\"'"))[0].lower()
            if name in WITHOUT_ARM64:
                found.setdefault(name, item)
    return [finding("library-without-arm64", "blocker", f"vcpkg does not offer {name} for Windows Arm64",
                    f"Checked {CHECKED}. Look for a newer version that supports it, replace the library, or build without the feature that uses it.",
                    [where], "dependency") for name, where in sorted(found.items())]

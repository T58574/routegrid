"""Volume control — UI-only module.

NOT registered in ToolRegistry (not an LLM tool).
Called directly from web_server.py REST endpoints (/api/volume).
Has get_tool_definitions() for consistency but it is intentionally
not imported in registry.register_all_tools().
"""
import asyncio
import logging
import subprocess

logger = logging.getLogger(__name__)

# PowerShell script to interact with Windows audio via IAudioEndpointVolume COM interface.
# Uses Add-Type once to load the required .NET interop, then calls methods on the
# default audio endpoint. This avoids any external Python dependencies.
#
# Vtable offsets for IAudioEndpointVolume (InterfaceIsIUnknown, after 3 IUnknown slots):
#   0  RegisterControlChangeNotify
#   1  UnregisterControlChangeNotify
#   2  GetChannelCount
#   3  SetMasterVolumeLevel
#   4  GetMasterVolumeLevel
#   5  SetMasterVolumeLevelScalar  ← used
#   6  GetMasterVolumeLevelScalar  ← used
#   7  SetChannelVolumeLevel
#   8  GetChannelVolumeLevel
#   9  SetChannelVolumeLevelScalar
#  10  GetChannelVolumeLevelScalar
#  11  GetVolumeStepInfo
#  12  VolumeStepUp
#  13  VolumeStepDown
#  14  QueryHardwareSupport
#  15  GetVolumeRange
#  16  GetMute  ← used
#  17  SetMute  ← used
#
# IMMDeviceEnumerator vtable:
#   0  EnumAudioEndpoints
#   1  GetDefaultAudioEndpoint  ← used

_PS_AUDIO_INIT = r"""
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;

[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAudioEndpointVolume {
    int _0(); int _1(); int _2(); int _3(); int _4();
    int SetMasterVolumeLevelScalar(float fLevel, ref Guid pguidEventContext);
    int GetMasterVolumeLevelScalar(out float pfLevel);
    int _7(); int _8(); int _9(); int _10(); int _11(); int _12(); int _13(); int _14(); int _15();
    int GetMute([MarshalAs(UnmanagedType.Bool)] out bool pbMute);
    int SetMute([MarshalAs(UnmanagedType.Bool)] bool bMute, ref Guid pguidEventContext);
}

[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IMMDevice {
    int Activate(ref Guid iid, int dwClsCtx, IntPtr pActivationParams, [MarshalAs(UnmanagedType.IUnknown)] out object ppInterface);
}

[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IMMDeviceEnumerator {
    int _EnumAudioEndpoints();
    int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice ppDevice);
}

[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]
public class MMDeviceEnumeratorComObject { }

public class AudioManager {
    public static IAudioEndpointVolume GetVolumeObject() {
        var enumerator = (IMMDeviceEnumerator)(new MMDeviceEnumeratorComObject());
        IMMDevice dev;
        enumerator.GetDefaultAudioEndpoint(0, 1, out dev);
        Guid iid = typeof(IAudioEndpointVolume).GUID;
        object o;
        dev.Activate(ref iid, 1, IntPtr.Zero, out o);
        return (IAudioEndpointVolume)o;
    }
}
'@
"""


def _run_ps(script: str) -> str:
    """Run a PowerShell script and return stdout."""
    full_script = _PS_AUDIO_INIT + "\n" + script
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", full_script],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if result.returncode != 0:
        err = result.stderr.strip()
        raise RuntimeError(f"PowerShell error: {err}")
    return result.stdout.strip()


async def set_volume(percent: int) -> str:
    """Set system volume to a value between 0 and 100."""

    def _work() -> str:
        level = max(0, min(100, percent))
        scalar = f"{level / 100.0:.4f}"
        script = f"""
$vol = [AudioManager]::GetVolumeObject()
$guid = [System.Guid]::Empty
$vol.SetMasterVolumeLevelScalar([float]{scalar}, [ref]$guid)
$newLevel = [float]0.0
$vol.GetMasterVolumeLevelScalar([ref]$newLevel)
Write-Output ([math]::Round($newLevel * 100))
"""
        result = _run_ps(script)
        return f"Volume set: {result}%"

    return await asyncio.to_thread(_work)


async def get_volume() -> str:
    """Get current system volume level and mute status."""

    def _work() -> str:
        script = """
$vol = [AudioManager]::GetVolumeObject()
$level = 0.0
$vol.GetMasterVolumeLevelScalar([ref]$level)
$muted = $false
$vol.GetMute([ref]$muted)
Write-Output "$([math]::Round($level * 100))|$muted"
"""
        result = _run_ps(script)
        parts = result.split("|")
        if len(parts) < 2:
            return f"Failed to get volume (response: {result})"
        level = parts[0]
        muted = parts[1].strip().lower() == "true"
        mute_status = "yes" if muted else "no"
        return f"Volume: {level}%, Muted: {mute_status}"

    return await asyncio.to_thread(_work)


async def set_mute(muted: bool) -> str:
    """Enable or disable mute."""

    def _work() -> str:
        mute_val = "$true" if muted else "$false"
        script = f"""
$vol = [AudioManager]::GetVolumeObject()
$guid = [System.Guid]::Empty
$vol.SetMute({mute_val}, [ref]$guid)
$state = $false
$vol.GetMute([ref]$state)
Write-Output $state
"""
        result = _run_ps(script)
        state = result.strip().lower() == "true"
        if state:
            return "Muted"
        return "Unmuted"

    return await asyncio.to_thread(_work)


def get_tool_definitions() -> list[dict]:
    """Return tool definitions for registration."""
    return [
        {
            "name": "set_volume",
            "description": "Set system volume to a specific percentage (0-100).",
            "parameters": {
                "type": "object",
                "properties": {
                    "percent": {
                        "type": "integer",
                        "description": "Volume level from 0 to 100",
                    },
                },
                "required": ["percent"],
            },
            "func": set_volume,
        },
        {
            "name": "get_volume",
            "description": "Get current system volume level (0-100%) and mute status.",
            "parameters": {"type": "object", "properties": {}},
            "func": get_volume,
        },
        {
            "name": "set_mute",
            "description": "Enable or disable mute (silent mode). Set to true to mute, false to unmute.",
            "parameters": {
                "type": "object",
                "properties": {
                    "muted": {
                        "type": "boolean",
                        "description": "true to mute, false to unmute",
                    },
                },
                "required": ["muted"],
            },
            "func": set_mute,
        },
    ]

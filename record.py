"""Caption and encode frames from a --test-reactions --record run with ffmpeg."""
import argparse
import json
from pathlib import Path
import subprocess

LABELS = {
    "idle": "Idle",
    "wake": "Someone arrives   /   Look up",
    "greeting": "Hello   /   Wave",
    "listening": "Listening   /   Turn toward the speaker",
    "agree": "Acknowledgement   /   Nod",
    "confused": "Unclear request   /   Tilt head",
    "happy": "Praise   /   Sway",
    "follow_hand": "Pointing gesture   /   Follow the hand",
    "thinking": "Waiting for an answer   /   Think",
    "stopped": "Stop   /   Ignore new expressions",
    "task": "Task hold   /   Block greeting",
}


def encode(folder, output):
    trace = json.loads((folder / "trace.json").read_text())
    filters = ["pad=iw:ih+84:0:0:0x20292f",
               "drawtext=text='EdBot   /   SO-101     +     Reaction demo     /     Simulated inputs':"
               "fontcolor=0xffad63:fontsize=16:x=28:y=774"]
    previous = None
    for i, row in enumerate(trace):
        if row["action"] == previous:
            continue
        previous = row["action"]
        end = next((j for j in range(i+1, len(trace)) if trace[j]["action"] != previous), len(trace))
        filters.append(f"drawtext=text='{LABELS[previous]}':fontcolor=white:fontsize=25:"
                       f"x=26:y=801:enable='between(n,{i},{end-1})'")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-framerate", "20", "-start_number", "1",
                    "-i", str(folder / "frames/%04d.jpg"), "-frames:v", str(len(trace)),
                    "-vf", ",".join(filters), "-pix_fmt", "yuv420p", "-c:v", "libx264",
                    "-crf", "17", "-movflags", "+faststart", str(output)], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    encode(args.folder, args.output)

"""The judges: Miai (main), Mortal (independent second opinion) and a tenpai reader."""

from __future__ import annotations

import sys

import numpy as np

from . import MODELS, VENDOR_LIB

MIKIRI = "libmikiri_c." + ("dylib" if sys.platform == "darwin" else "so")
TEMPERATURE = 0.1  # same as mjai-reviewer's default, so percentages are comparable


class Miai:
    """Bot C pays places 30/15/0/-45, the proportions of Tenhou's 7-dan Houou points.

    The others only give a second opinion: A chases 1st, B is balanced, and H has C's goal but
    its own weights, tuned on human games to do well against people.
    """

    BOT = "C"
    OTHERS = ("A", "B", "H")

    def __init__(self):
        from mikiri import MikiriLibrary

        self.lib = MikiriLibrary(VENDOR_LIB / MIKIRI)
        self.model = self.lib.load_file(MODELS / "riichi-4p-2612.safetensors")
        self.tuned = self.lib.load_file(MODELS / "riichi-4p-H-2612.safetensors")
        self.scoring = self.lib.scoring(4, self.BOT)
        lo, hi = self.model.info.value_support
        self.support = np.linspace(lo, hi, self.model.info.value_bins)

    def session(self, seat: int, east_only: bool, bot: str = BOT):
        model = self.tuned if bot == "H" else self.model
        return model.new_mjai_session(seat=seat, bot=bot, east_only=east_only, top_k=128)

    def pt(self, reward: float, bot: str = BOT) -> float:
        scoring = self.scoring if bot == self.BOT else self.lib.scoring(4, bot)
        return float(scoring.pt(reward))


class Mortal:
    def __init__(self):
        import torch
        from model import DQN, Brain

        # weights_only: a checkpoint from the internet must not be able to run code
        state = torch.load(MODELS / "mortal.pth", weights_only=True, map_location="cpu")
        cfg = state["config"]
        self.version = cfg["control"]["version"]
        self.brain = Brain(version=self.version, **cfg["resnet"]).eval()
        self.dqn = DQN(version=self.version).eval()
        self.brain.load_state_dict(state["mortal"])
        self.dqn.load_state_dict(state["current_dqn"])
        self.device = "mps" if torch.backends.mps.is_available() else "cpu"
        self.brain.to(self.device)
        self.dqn.to(self.device)

    def probs(self, obs: np.ndarray, mask: np.ndarray, batch: int = 128) -> np.ndarray:
        import torch

        out = []
        with torch.inference_mode():
            for i in range(0, len(obs), batch):
                o = torch.as_tensor(obs[i:i + batch], device=self.device)
                m = torch.as_tensor(mask[i:i + batch], device=self.device)
                q = self.dqn(self.brain(o), m).float()
                out.append((q / TEMPERATURE).softmax(-1).cpu().numpy())
        return np.concatenate(out)


class Reader:
    """Chance that each opponent is tenpai, from what our seat can see."""

    def __init__(self):
        import onnxruntime as ort

        self.s = ort.InferenceSession(str(MODELS / "tenpai.onnx"),
                                      providers=["CPUExecutionProvider"])

    def tenpai(self, obs: np.ndarray, batch: int = 128) -> np.ndarray:
        return np.concatenate([self.s.run(["tenpai"], {"obs": obs[i:i + batch]})[0]
                               for i in range(0, len(obs), batch)])

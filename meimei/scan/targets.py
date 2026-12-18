"""The price targets from alerts.json."""

from dataclasses import dataclass, field

from ..models import CPU_MODELS, Category, cpu_model_from_title
from .files import config_dir, read_json

_DEFAULT_CPU = {"9850X3D": 350, "9800X3D": 300}


@dataclass
class Thresholds:
    """Alert targets in whole euros."""

    gpu_under_eur: int | None
    ram_under_eur: dict[int, int]
    cpu_under_eur: dict[str, int] = field(default_factory=lambda: dict(_DEFAULT_CPU))
    rtx_5080_under_eur: int | None = 1300
    rtx_5070_ti_under_eur: int | None = 1100

    @classmethod
    def default(cls):
        return cls(850, {16: 150, 32: 300, 64: 600})

    @classmethod
    def from_json(cls, data):
        def euros(value):
            if type(value) is not int or value < 0:
                raise ValueError(f"alert targets must be whole euro amounts, not {value!r}")
            return value

        # ps5_pro_under_eur is accepted and ignored so that old config files still load.
        known = {
            "gpu_under_eur",
            "rtx_5080_under_eur",
            "rtx_5070_ti_under_eur",
            "ram_under_eur",
            "cpu_under_eur",
            "ps5_pro_under_eur",
        }
        if not isinstance(data, dict) or set(data) - known:
            raise ValueError(f"alerts.json may only contain {', '.join(sorted(known))}")
        default = cls.default()
        gpu = data.get("gpu_under_eur", default.gpu_under_eur)
        rtx_5080 = data.get("rtx_5080_under_eur", default.rtx_5080_under_eur)
        rtx_5070_ti = data.get("rtx_5070_ti_under_eur", default.rtx_5070_ti_under_eur)
        ram = data.get("ram_under_eur", default.ram_under_eur)
        if not isinstance(ram, dict):
            raise ValueError("ram_under_eur must map kit sizes to euro amounts")
        cpu = data.get("cpu_under_eur", default.cpu_under_eur)
        if not isinstance(cpu, dict) or set(cpu) - set(CPU_MODELS):
            raise ValueError(f"cpu_under_eur may only contain {', '.join(CPU_MODELS)}")
        return cls(
            None if gpu is None else euros(gpu),
            {int(size): euros(value) for size, value in ram.items()},
            {model: euros(value) for model, value in cpu.items()},
            None if rtx_5080 is None else euros(rtx_5080),
            None if rtx_5070_ti is None else euros(rtx_5070_ti),
        )

    @classmethod
    def load(cls):
        data = read_json(config_dir() / "alerts.json")
        return cls.default() if data is None else cls.from_json(data)

    def to_json(self):
        return {
            "gpu_under_eur": self.gpu_under_eur,
            "rtx_5080_under_eur": self.rtx_5080_under_eur,
            "rtx_5070_ti_under_eur": self.rtx_5070_ti_under_eur,
            "ram_under_eur": {
                str(size): self.ram_under_eur[size] for size in sorted(self.ram_under_eur)
            },
            "cpu_under_eur": {
                model: self.cpu_under_eur[model]
                for model in CPU_MODELS
                if model in self.cpu_under_eur
            },
        }

    def target(self, category, offer):
        """The target for a listing in cents, if it has one."""
        if category is Category.GPU:
            euros = self.gpu_under_eur
        elif category is Category.RTX_5080:
            euros = self.rtx_5080_under_eur
        elif category is Category.RTX_5070_TI:
            euros = self.rtx_5070_ti_under_eur
        elif category is Category.CPU:
            model = offer.cpu_model or cpu_model_from_title(offer.title)
            euros = self.cpu_under_eur.get(model)
        else:
            euros = self.ram_under_eur.get(offer.ram_gb)
        return euros * 100 if euros else None

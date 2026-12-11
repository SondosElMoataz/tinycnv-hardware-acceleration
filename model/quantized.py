from brevitas.inject.enum import ScalingImplType
from brevitas.nn import QuantConv2d, QuantIdentity, QuantLinear, QuantReLU
from brevitas.quant import Int8WeightPerTensorFloat, Uint8ActPerTensorFloatMaxInit
from torch import nn

from model.tinycnv import TinyCNV


class QuantTinyCNV(TinyCNV):
    """W4A4 fake-quantized reference; forward returns FP32 training logits."""

    def __init__(self, config=None):
        super().__init__(config)
        quantization = self.config["quantization"]
        weight_options = {
            "weight_quant": Int8WeightPerTensorFloat,
            "weight_bit_width": quantization["weight_bits"],
            "weight_narrow_range": quantization["weight_narrow_range"],
        }
        activation_options = {
            "act_quant": Uint8ActPerTensorFloatMaxInit,
            "bit_width": quantization["activation_bits"],
            "max_val": quantization["activation_initial_max"],
        }
        self.input_quant = QuantIdentity(
            act_quant=Uint8ActPerTensorFloatMaxInit,
            bit_width=quantization["input_bits"],
            max_val=1.0,
            scaling_impl_type=ScalingImplType.CONST,
        )
        for name, layer in list(self.features.named_children()):
            if isinstance(layer, nn.Conv2d):
                self.features.add_module(
                    name,
                    QuantConv2d(
                        layer.in_channels,
                        layer.out_channels,
                        layer.kernel_size,
                        stride=layer.stride,
                        padding=layer.padding,
                        bias=layer.bias is not None,
                        **weight_options,
                    ),
                )
            elif isinstance(layer, nn.ReLU):
                self.features.add_module(name, QuantReLU(**activation_options))
        for name in ("fc1", "fc2"):
            layer = getattr(self, name)
            setattr(
                self,
                name,
                QuantLinear(
                    layer.in_features,
                    layer.out_features,
                    bias=layer.bias is not None,
                    **weight_options,
                ),
            )
        self.relu4 = QuantReLU(**activation_options)

    @classmethod
    def from_fp32(cls, reference):
        """Copy FP32 weights and BatchNorm state; initialize quantizer scales."""
        parameter = next(reference.parameters())
        quantized = cls(reference.config).to(
            device=parameter.device, dtype=parameter.dtype
        )
        state = quantized.state_dict()
        state.update(reference.state_dict())
        quantized.load_state_dict(state)
        return quantized.train(reference.training)

    def forward(self, inputs):
        return super().forward(self.input_quant(inputs))

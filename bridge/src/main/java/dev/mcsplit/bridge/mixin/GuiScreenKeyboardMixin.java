package dev.mcsplit.bridge.mixin;

import dev.mcsplit.bridge.BridgeController;
import net.minecraft.client.gui.GuiScreen;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(value = GuiScreen.class, priority = 1500)
public abstract class GuiScreenKeyboardMixin {
    @Inject(method = "func_146282_l", at = @At("HEAD"), cancellable = true)
    private void bridge$blockKeyboardInput(CallbackInfo ci) {
        if (BridgeController.isKeyboardBlocked()) ci.cancel();
    }
}

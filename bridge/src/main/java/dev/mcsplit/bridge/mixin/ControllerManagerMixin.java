package dev.mcsplit.bridge.mixin;

import dev.mcsplit.bridge.BridgeController;
import net.minecraft.client.gui.GuiScreen;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
import wily.legacy.client.control.ControllerManager;

@Mixin(value = ControllerManager.class, priority = 1500)
public abstract class ControllerManagerMixin {
    @Inject(method = "update", at = @At("HEAD"), cancellable = true)
    private void bridge$update(CallbackInfo ci) {
        if (BridgeController.handleControllerUpdate()) {
            ci.cancel();
        }
    }

    @Inject(method = "simulateScreenKey", at = @At("HEAD"))
    private static void bridge$logScreenKey(GuiScreen screen, int key, CallbackInfo ci) {
        BridgeController.logScreenKey(screen, key);
    }
}

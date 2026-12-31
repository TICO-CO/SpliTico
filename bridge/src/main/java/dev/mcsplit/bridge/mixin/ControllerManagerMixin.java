package dev.mcsplit.bridge.mixin;

import dev.mcsplit.bridge.BridgeController;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
import wily.legacy.client.control.ControllerManager;

@Mixin(value = ControllerManager.class, priority = 1500)
public abstract class ControllerManagerMixin {
    @Inject(method = "update", at = @At("HEAD"), cancellable = true)
    private void bridge$update(CallbackInfo ci) {
        if (BridgeController.updateManager()) {
            ci.cancel();
        }
    }
}

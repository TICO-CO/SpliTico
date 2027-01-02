package dev.mcsplit.bridge.mixin;

import dev.mcsplit.bridge.BridgeController;
import net.minecraft.util.MouseHelper;
import org.lwjgl.input.Mouse;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(value = MouseHelper.class, priority = 1500)
public abstract class MouseHelperMixin {
    @Inject(method = "func_74372_a", at = @At("HEAD"), cancellable = true)
    private void bridge$noGrab(CallbackInfo ci) {
        if (BridgeController.isMouseBlocked()) {
            Mouse.setGrabbed(false);
            ci.cancel();
        }
    }

    @Inject(method = "func_74373_b", at = @At("HEAD"), cancellable = true)
    private void bridge$noUngrabRecenter(CallbackInfo ci) {
        if (BridgeController.isMouseBlocked()) {
            Mouse.setGrabbed(false);
            ci.cancel();
        }
    }

    @Inject(method = "func_74374_c", at = @At("HEAD"), cancellable = true)
    private void bridge$zeroMouseDelta(CallbackInfo ci) {
        if (BridgeController.isMouseBlocked()) {
            MouseHelperAccessor accessor = (MouseHelperAccessor) (Object) this;
            accessor.bridge$setDeltaX(0);
            accessor.bridge$setDeltaY(0);
            ci.cancel();
        }
    }
}

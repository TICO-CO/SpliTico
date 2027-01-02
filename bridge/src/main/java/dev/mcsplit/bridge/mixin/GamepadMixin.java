package dev.mcsplit.bridge.mixin;

import dev.mcsplit.bridge.BridgeController;
import dev.splitscreen.Gamepad;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Shadow;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Coerce;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

@Mixin(value = Gamepad.class, priority = 1500)
public abstract class GamepadMixin {
    @Shadow
    private static boolean mergeAll;

    @Inject(method = "player1UsesController", at = @At("HEAD"), cancellable = true)
    private static void bridge$noAutoPlayer1Pad(CallbackInfoReturnable<Boolean> cir) {
        if (BridgeController.isInGameWorld()) {
            cir.setReturnValue(false);
        }
    }

    @Inject(method = "anyPressed", at = @At("HEAD"), cancellable = true)
    private static void bridge$suppressAutoPauseStart(int button, CallbackInfoReturnable<Boolean> cir) {
        if (button == Gamepad.START && BridgeController.isInGameWorld()) {
            cir.setReturnValue(false);
        }
    }

    @Inject(method = "refreshDevices", at = @At("TAIL"))
    private static void bridge$lockScreenDevicesAfterRefresh(CallbackInfo ci) {
        if (BridgeController.isInGameWorld()) {
            BridgeController.forceDeviceAssignments();
        }
    }

    @Inject(method = "identify", at = @At("HEAD"), cancellable = true)
    private static void bridge$skipAutoSeatIdentify(int seat, @Coerce Object device, CallbackInfo ci) {
        if (BridgeController.isInGameWorld()) {
            ci.cancel();
        }
    }

    @Inject(method = "pollTick", at = @At("TAIL"))
    private static void bridge$separatePlayerPads(CallbackInfo ci) {
        // Never merge controllers into Player 1; keep every seat bound only
        // to the device explicitly assigned to its screen.
        if (BridgeController.isInGameWorld()) {
            mergeAll = false;
            BridgeController.forceDeviceAssignments();
        }
    }
}

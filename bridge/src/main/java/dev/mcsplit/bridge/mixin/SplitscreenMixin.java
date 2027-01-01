package dev.mcsplit.bridge.mixin;

import dev.mcsplit.bridge.BridgeController;
import dev.splitscreen.PlayerContext;
import dev.splitscreen.Splitscreen;
import net.minecraft.client.Minecraft;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.Redirect;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

@Mixin(value = Splitscreen.class, priority = 1500)
public abstract class SplitscreenMixin {
    @Inject(method = "player1Controller", at = @At("HEAD"), cancellable = true)
    private static void bridge$player1Controller(CallbackInfoReturnable<Boolean> cir) {
        if (BridgeController.isBridgeActive()) {
            cir.setReturnValue(false);
        }
    }

    @Inject(method = "controllerPointerActive", at = @At("HEAD"), cancellable = true)
    private static void bridge$controllerPointerActive(CallbackInfoReturnable<Boolean> cir) {
        if (BridgeController.isBridgeActive()) {
            cir.setReturnValue(false);
        }
    }

    @Inject(method = "handleGamepadActions(Lnet/minecraft/client/Minecraft;)V", at = @At("HEAD"), cancellable = true)
    private static void bridge$handleGamepadActions(Minecraft mc, CallbackInfo ci) {
        if (BridgeController.isBridgeActive()) {
            if (mc.currentScreen == null) {
                BridgeController.runKeyBinds(mc);
            }
            ci.cancel();
        }
    }

    @Inject(method = "handleScreens", at = @At("HEAD"), cancellable = true)
    private static void bridge$handleScreens(Minecraft mc, CallbackInfo ci) {
        if (BridgeController.isBridgeActive()) {
            ci.cancel();
        }
    }

    @Inject(method = "applyGamepadLook", at = @At("HEAD"), cancellable = true)
    private static void bridge$applyGamepadLook(Minecraft mc, float seconds, CallbackInfo ci) {
        if (BridgeController.isBridgeActive()) {
            ci.cancel();
        }
    }

    @Redirect(method = "renderPlayer", at = @At(value = "INVOKE",
              target = "Ldev/splitscreen/Splitscreen;runAs(Ldev/splitscreen/PlayerContext;Ljava/lang/Runnable;)V"))
    private static void bridge$renderAs(PlayerContext ctx, Runnable action) {
        Splitscreen.runAs(ctx, () -> {
            BridgeController.updateForContext();
            action.run();
        });
    }
}

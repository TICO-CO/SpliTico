package dev.mcsplit.bridge.mixin;

import dev.mcsplit.bridge.BridgeController;
import dev.splitscreen.PlayerContext;
import dev.splitscreen.Splitscreen;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.GuiScreen;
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

    @Inject(method = "handleGamepadActions(Lnet/minecraft/client/Minecraft;Z)V", at = @At("HEAD"), cancellable = true)
    private static void bridge$handleGamepadActionsPrivate(Minecraft mc, boolean primary, CallbackInfo ci) {
        if (BridgeController.isBridgeActive()) {
            if (mc.currentScreen == null && !primary) {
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

    /**
     * Legacy4J owns control tooltips and the inventory pointer. Splitscreen's
     * own drawCursor pass still renders its prompt card (including the stale
     * virtual-keyboard hint) and cursor on secondary viewports, so skip it.
     */
    @Inject(method = "drawCursor", at = @At("HEAD"), cancellable = true)
    private static void bridge$drawCursor(GuiScreen screen, int mouseX, int mouseY, CallbackInfo ci) {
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
            BridgeController.updateForContext(ctx.index);
            action.run();
        });
    }

    @Inject(method = "afterPrimaryTick", at = @At("HEAD"))
    private static void bridge$tickEarly(CallbackInfo ci) {
        BridgeController.tickEarly(Minecraft.getMinecraft());
    }

    @Inject(method = "afterPrimaryTick", at = @At("TAIL"))
    private static void bridge$tickJoin(CallbackInfo ci) {
        BridgeController.tickJoin(Minecraft.getMinecraft());
    }

    @Inject(method = "leave(I)V", at = @At("TAIL"))
    private static void bridge$resetPlayer(int index, CallbackInfo ci) {
        BridgeController.resetPlayer(index, Minecraft.getMinecraft());
    }

    @Inject(method = "leave()V", at = @At("TAIL"))
    private static void bridge$resetAll(CallbackInfo ci) {
        BridgeController.clearAllTransientState();
    }
}

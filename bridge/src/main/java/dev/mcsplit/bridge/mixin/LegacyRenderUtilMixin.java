package dev.mcsplit.bridge.mixin;

import dev.mcsplit.bridge.BridgeController;
import net.minecraft.client.Minecraft;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;
import wily.legacy.client.LegacyRenderUtil;

/**
 * Legacy4J's automatic GUI scale only looks at viewport height. In a split
 * viewport that is too wide for the fixed Legacy4J screen layouts, so cap the
 * auto scale by the current viewport's width as well.
 */
@Mixin(value = LegacyRenderUtil.class, priority = 1500)
public abstract class LegacyRenderUtilMixin {
    @Inject(method = "getAutoGuiScale", at = @At("HEAD"), cancellable = true)
    private static void bridge$autoGuiScale(CallbackInfoReturnable<Integer> cir) {
        Minecraft mc = Minecraft.getMinecraft();
        if (mc == null || mc.gameSettings == null) {
            return;
        }
        // Only automatic GUI scale goes through Legacy4J's helper; a fixed
        // scale chosen by the user is calculated by vanilla directly.
        if (mc.gameSettings.guiScale != 0 || !BridgeController.isSplitViewportActive()) {
            return;
        }
        cir.setReturnValue(BridgeController.splitSafeAutoGuiScale(mc.displayWidth, mc.displayHeight));
    }
}

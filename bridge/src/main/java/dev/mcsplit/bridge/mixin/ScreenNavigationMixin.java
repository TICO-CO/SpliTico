package dev.mcsplit.bridge.mixin;

import dev.mcsplit.bridge.BridgeController;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Redirect;

/**
 * Legacy4J's slot cursor movement scores targets using
 * primary distance + perpendicular gap * 2, which still picks a diagonal slot
 * when nothing is directly aligned. In split-screen inventories, pressing d-pad
 * up/down would jump to a slot in another column. Reject diagonal candidates
 * by making any perpendicular gap prohibitively expensive.
 */
@Mixin(targets = "wily.legacy.client.control.ScreenNavigation", priority = 1500)
public abstract class ScreenNavigationMixin {
    @Redirect(
            method = "stepPointer",
            at = @At(value = "INVOKE",
                    target = "Lwily/legacy/client/control/ScreenNavigation;gap(IIII)D"))
    private static double bridge$axisAlignedGap(int min, int max, int otherMin, int otherMax) {
        double gap = max <= otherMin ? otherMin - max : (otherMax <= min ? min - otherMax : 0.0);
        if (gap > 0.0 && BridgeController.isSplitViewportActive()) {
            return Double.POSITIVE_INFINITY;
        }
        return gap;
    }
}

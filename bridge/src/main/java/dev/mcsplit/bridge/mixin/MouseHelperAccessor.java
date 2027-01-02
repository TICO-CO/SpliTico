package dev.mcsplit.bridge.mixin;

import net.minecraft.util.MouseHelper;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.gen.Accessor;

@Mixin(MouseHelper.class)
public interface MouseHelperAccessor {
    @Accessor("field_74377_a")
    int bridge$getDeltaX();

    @Accessor("field_74377_a")
    void bridge$setDeltaX(int value);

    @Accessor("field_74375_b")
    int bridge$getDeltaY();

    @Accessor("field_74375_b")
    void bridge$setDeltaY(int value);
}

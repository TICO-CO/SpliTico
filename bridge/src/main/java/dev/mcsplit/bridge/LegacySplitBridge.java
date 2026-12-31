package dev.mcsplit.bridge;

import net.minecraftforge.fml.common.Mod;
import org.apache.logging.log4j.LogManager;
import org.apache.logging.log4j.Logger;

@Mod(modid = LegacySplitBridge.MODID, name = "Legacy Splitscreen Bridge", version = "0.1.0", clientSideOnly = true,
     acceptableRemoteVersions = "*")
public class LegacySplitBridge {
    public static final String MODID = "legacysplitbridge";
    public static final Logger LOGGER = LogManager.getLogger("LegacySplitBridge");
}

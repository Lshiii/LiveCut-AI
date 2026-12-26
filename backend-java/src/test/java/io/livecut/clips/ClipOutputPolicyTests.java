package io.livecut.clips;

import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class ClipOutputPolicyTests {
    @Test void newTranscriptRoughCutsUseCoverageWithoutIncludingAsrOrVisualProtocols() {
        assertEquals(34, ClipOutputPolicy.requiredProtocol(ClipOutputPolicy.WHOLE_VIDEO, null));
        assertTrue(ClipOutputPolicy.transcriptRoughCutProtocol(10));
        assertTrue(ClipOutputPolicy.transcriptRoughCutProtocol(20));
        assertTrue(ClipOutputPolicy.transcriptRoughCutProtocol(21));
        assertTrue(ClipOutputPolicy.transcriptRoughCutProtocol(22));
        assertTrue(ClipOutputPolicy.transcriptRoughCutProtocol(23));
        assertTrue(ClipOutputPolicy.transcriptRoughCutProtocol(24));
        assertTrue(ClipOutputPolicy.transcriptRoughCutProtocol(25));
        assertTrue(ClipOutputPolicy.transcriptRoughCutProtocol(26));
        assertTrue(ClipOutputPolicy.transcriptRoughCutProtocol(27));
        assertTrue(ClipOutputPolicy.transcriptRoughCutProtocol(28));
        assertTrue(ClipOutputPolicy.transcriptRoughCutProtocol(29));
        assertTrue(ClipOutputPolicy.transcriptRoughCutProtocol(30));
        assertTrue(ClipOutputPolicy.transcriptRoughCutProtocol(34));
        assertTrue(ClipOutputPolicy.transcriptRoughCutProtocol(37));
        assertTrue(ClipOutputPolicy.transcriptRoughCutProtocol(39));
        assertTrue(ClipOutputPolicy.transcriptRoughCutProtocol(40));
        for (int protocol : new int[]{1,7,9,11,19,31,32,33,35,36,38})
            assertFalse(ClipOutputPolicy.transcriptRoughCutProtocol(protocol));
        assertFalse(ClipOutputPolicy.transcriptContextProtocol(10));
        for (int protocol : new int[]{20,21,22,23,24,25,26,27,28,29,30,34}) assertTrue(ClipOutputPolicy.transcriptContextProtocol(protocol));
        assertEquals(7, ClipOutputPolicy.requiredProtocol(ClipOutputPolicy.SINGLE_MONTAGE, null));
    }

    @Test void transcriptPromptComesFromTheFrozenProtocolRatherThanThePlanPayload() {
        assertEquals("rough-cut-clips-v1", ClipOutputPolicy.transcriptPrompt(null));
        for (int protocol : new int[]{10,20,21,22,23,24,25,26,27})
            assertEquals("rough-cut-clips-v1", ClipOutputPolicy.transcriptPrompt(protocol));
        assertEquals("rough-cut-clips-v2", ClipOutputPolicy.transcriptPrompt(28));
        assertEquals("rough-cut-clips-v3", ClipOutputPolicy.transcriptPrompt(29));
        assertEquals("rough-cut-clips-v4", ClipOutputPolicy.transcriptPrompt(30));
        assertEquals("rough-cut-clips-v5", ClipOutputPolicy.transcriptPrompt(34));
        assertEquals("rough-cut-clips-v6", ClipOutputPolicy.transcriptPrompt(37));
        assertEquals("rough-cut-clips-v7", ClipOutputPolicy.transcriptPrompt(39));
        assertEquals("rough-cut-clips-v8", ClipOutputPolicy.transcriptPrompt(40));
    }

    @Test void visualDurationRevisionsRetainTheCorrectScreenScopeAndPrompt() {
        assertEquals(35, ClipOutputPolicy.requiredProtocol(ClipVisualReview.POLICY, null));
        for (int protocol : new int[]{11,14,15,16,17,18,19,35,36}) {
            assertTrue(ClipVisualReview.supportsProtocol(protocol));
            assertEquals(protocol==19 || protocol==36, ClipVisualReview.usesScreen(protocol));
            assertEquals(protocol>=35 ? "rough-cut-visual-v2" : "rough-cut-visual-v1", ClipVisualReview.prompt(protocol));
        }
        for (int protocol : new int[]{10,12,13,20,30,31,32,33,34,37})
            assertFalse(ClipVisualReview.supportsProtocol(protocol));
    }

    @Test void onlyExplicitInstructionsToCombineUseOneOutput() {
        for (String instruction : new String[]{
                "把开头的qwen系列模型开源宣传和qwen3 embedding和reranker模型介绍剪辑到一起",
                "把两段剪到一起", "把访谈和开场合成一条", "把三个讲解拼成一个视频", "把不同类别的例子剪到一起"}) {
            assertEquals(ClipOutputPolicy.SINGLE_MONTAGE, ClipOutputPolicy.detect(instruction), instruction);
        }
        for (String instruction : new String[]{
                "别把两段剪到一起", "不要合成一条", "把两段剪到一起，另将两段分别导出",
                "提取两个章节", "截取讲到“把三段剪到一起”的原句", "分别找到两个模型的介绍"}) {
            assertNull(ClipOutputPolicy.detect(instruction), instruction);
        }
    }
}

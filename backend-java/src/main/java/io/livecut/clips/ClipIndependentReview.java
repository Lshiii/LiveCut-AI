package io.livecut.clips;

import static io.livecut.clips.ClipPlanValidator.*;

import java.util.HashMap;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;
import tools.jackson.databind.JsonNode;

final class ClipIndependentReview {
    static final String MODE = "independent_v1";
    static final int PROTOCOL = 9;
    static final String FIELD = "independent_review";
    private static final Pattern MODEL = Pattern.compile("[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}");

    private ClipIndependentReview() {}

    static boolean validModel(String value) {
        return value != null && MODEL.matcher(value).matches();
    }

    static boolean hasVerdict(JsonNode plan) {
        for (var verdict : plan.path("provenance").path(FIELD).path("verdicts"))
            if (!"UNCHECKED".equals(verdict.path("status").asText())) return true;
        return false;
    }

    static void validate(JsonNode plan, Map<String, Object> request, Map<String, Integer> order, boolean initial) {
        String model = (String) request.get("review_model_id");
        var provenance = plan.path("provenance");
        if (model == null) {
            if (provenance.has(FIELD)) throw bad("Unexpected independent review report");
            return;
        }
        if (!validModel(model) || model.equalsIgnoreCase(provenance.path("text_model_id").asText())
                || request.get("source_answer_hash") != null || plan.has("component_candidates"))
            throw bad("Invalid independent reviewer configuration");
        var report = provenance.path(FIELD);
        fields(report, Set.of("model_id", "verdicts"));
        equal(report, "model_id", model);
        Map<String, JsonNode> outputs = new HashMap<>();
        plan.path("outputs").forEach(output -> outputs.put(output.path("output_id").asText(), output));
        for (var verdict : array(report, "verdicts", outputs.size(), outputs.size())) {
            fields(verdict, Set.of("output_id", "status", "reason", "evidence_utterance_ids"));
            var output = outputs.remove(id(verdict, "output_id"));
            String status = text(verdict, "status", 12);
            if (output == null || !Set.of("SUPPORTED", "DISPUTED", "UNCHECKED").contains(status)
                    || text(verdict, "reason", 1000).isBlank()) throw bad("Invalid independent verdict");
            boolean supported = "SUPPORTED".equals(status);
            if (!supported && "FOUND".equals(output.path("status").asText()))
                throw bad("An unchecked or disputed output must require human review");
            if (supported && "NOT_FOUND".equals(output.path("status").asText()))
                throw bad("Review cannot support an output without a candidate");
            boolean unchecked = "UNCHECKED".equals(status);
            int previous = -1;
            for (var evidence : array(verdict, "evidence_utterance_ids", unchecked ? 0 : 1, unchecked ? 0 : 12)) {
                var index = evidence.isString() ? order.get(evidence.stringValue()) : null;
                if (index == null || index <= previous
                        || initial && supported && !includes(output, index, order))
                    throw bad("Invalid independent review evidence");
                previous = index;
            }
        }
    }

    private static boolean includes(JsonNode output, int index, Map<String, Integer> order) {
        for (var part : output.path("parts"))
            if (index >= order.get(part.path("start_utterance_id").asText())
                    && index <= order.get(part.path("end_utterance_id").asText())) return true;
        return false;
    }
}

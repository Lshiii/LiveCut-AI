package io.livecut.web;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.NullSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.MediaType;
import org.springframework.mock.env.MockEnvironment;
import org.springframework.mock.web.MockServletContext;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.context.support.AnnotationConfigWebApplicationContext;
import org.springframework.web.servlet.config.annotation.EnableWebMvc;

class WorkbenchModeMvcTests {
    @Configuration(proxyBeanMethods = false)
    @EnableWebMvc
    static class WebOnly {}

    @ParameterizedTest
    @NullSource
    @ValueSource(strings = {"true", "false", "yes"})
    void modeOnlyUsesExplicitServerConfiguration(String configuredValue) throws Exception {
        var environment = new MockEnvironment();
        if (configuredValue != null) {
            environment.setProperty("LIVECUT_WORKBENCH_DEMO", configuredValue);
        }
        try (var context = new AnnotationConfigWebApplicationContext()) {
            context.setEnvironment(environment);
            context.setServletContext(new MockServletContext());
            context.register(WebOnly.class, WorkbenchModeController.class);
            context.refresh();

            var mvc = MockMvcBuilders.webAppContextSetup(context).build();
            mvc.perform(get("/api/workbench-mode").queryParam("demo", "true").header("X-LiveCut-Demo", "true"))
                    .andExpect(status().isOk())
                    .andExpect(header().string("Cache-Control", "no-store"))
                    .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_JSON))
                    .andExpect(content().string("{\"demo\":" + "true".equals(configuredValue) + "}"));
        }
    }
}

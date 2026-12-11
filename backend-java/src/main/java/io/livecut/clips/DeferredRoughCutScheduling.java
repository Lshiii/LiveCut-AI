package io.livecut.clips;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.concurrent.ThreadPoolTaskScheduler;

@Configuration(proxyBeanMethods = false)
class DeferredRoughCutScheduling {
    // Freezing a clip source reads verified artifacts. Keep that work off the maintenance scheduler.
    @Bean(defaultCandidate = false)
    ThreadPoolTaskScheduler deferredRoughCutScheduler() {
        var scheduler = new ThreadPoolTaskScheduler();
        scheduler.setThreadNamePrefix("livecut-deferred-cut-");
        scheduler.setAwaitTerminationSeconds(3);
        return scheduler;
    }
}

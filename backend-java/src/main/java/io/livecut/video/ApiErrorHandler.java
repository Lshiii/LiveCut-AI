package io.livecut.video;

import java.util.UUID;

import com.fasterxml.jackson.annotation.JsonProperty;
import io.livecut.jobs.JobException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataAccessException;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.transaction.TransactionException;
import org.springframework.web.HttpMediaTypeNotSupportedException;
import org.springframework.web.HttpRequestMethodNotSupportedException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.method.HandlerMethod;
import org.springframework.web.multipart.MaxUploadSizeExceededException;
import org.springframework.web.multipart.MultipartException;
import org.springframework.web.multipart.support.MissingServletRequestPartException;
import org.springframework.web.servlet.HandlerMapping;
import org.springframework.web.servlet.resource.NoResourceFoundException;
import org.springframework.web.util.DisconnectedClientHelper;

@RestControllerAdvice
public class ApiErrorHandler {
    private static final Logger LOG = LoggerFactory.getLogger(ApiErrorHandler.class);

    public record ApiError(@JsonProperty("error_code") String errorCode, String message, boolean retryable,
                           @JsonProperty("request_id") String requestId) {}

    @ExceptionHandler(JobException.class)
    ResponseEntity<ApiError> job(JobException failure) {
        return error(ResponseEntity.status(failure.getStatus()), failure.getCode(), failure.getMessage(), false);
    }

    @ExceptionHandler(HttpMessageNotReadableException.class)
    ResponseEntity<ApiError> invalidJson() {
        return error(ResponseEntity.badRequest(), "INVALID_JSON", "Provide a valid JSON request with the required field types", false);
    }

    @ExceptionHandler(HttpRequestMethodNotSupportedException.class)
    ResponseEntity<ApiError> methodNotAllowed() {
        return error(ResponseEntity.status(HttpStatus.METHOD_NOT_ALLOWED), "METHOD_NOT_ALLOWED", "HTTP method is not supported for this resource", false);
    }

    @ExceptionHandler(VideoApiException.class)
    ResponseEntity<ApiError> video(VideoApiException failure, HttpServletRequest request) {
        ResponseEntity.BodyBuilder response = ResponseEntity.status(failure.getStatus());
        if (sourceContent(request)) response.contentType(MediaType.APPLICATION_JSON);
        if (failure.getResourceLength() != null) {
            response.header(HttpHeaders.CONTENT_RANGE, "bytes */" + failure.getResourceLength());
        }
        return error(response, failure.getCode(), failure.getMessage(), false);
    }

    @ExceptionHandler(MaxUploadSizeExceededException.class)
    ResponseEntity<ApiError> tooLarge() {
        return error(ResponseEntity.status(HttpStatus.PAYLOAD_TOO_LARGE), "VIDEO_TOO_LARGE", "Video exceeds the upload size limit", false);
    }

    @ExceptionHandler({MissingServletRequestPartException.class, MultipartException.class})
    ResponseEntity<ApiError> multipart() {
        return error(ResponseEntity.badRequest(), "INVALID_MULTIPART", "Provide one MP4 file in multipart field file", false);
    }

    @ExceptionHandler(HttpMediaTypeNotSupportedException.class)
    ResponseEntity<ApiError> unsupportedType() {
        return error(ResponseEntity.status(HttpStatus.UNSUPPORTED_MEDIA_TYPE), "UNSUPPORTED_CONTENT_TYPE", "Request content type is not supported by this resource", false);
    }

    @ExceptionHandler({DataAccessException.class, TransactionException.class})
    ResponseEntity<ApiError> database() {
        return error(ResponseEntity.status(HttpStatus.SERVICE_UNAVAILABLE), "DATABASE_UNAVAILABLE", "Persistent business state is temporarily unavailable", true);
    }

    @ExceptionHandler(NoResourceFoundException.class)
    ResponseEntity<ApiError> notFound() {
        return error(ResponseEntity.status(HttpStatus.NOT_FOUND).contentType(MediaType.APPLICATION_JSON), "RESOURCE_NOT_FOUND", "Resource was not found", false);
    }

    @ExceptionHandler(Exception.class)
    ResponseEntity<ApiError> unexpected(Exception failure, HttpServletRequest request, HttpServletResponse response) throws Exception {
        boolean source = sourceContent(request);
        if (response.isCommitted() && "GET".equals(request.getMethod()) && source) {
            // A video response already on the wire cannot carry a second, JSON body.
            if (DisconnectedClientHelper.isClientDisconnectedException(failure)) {
                LOG.debug("Video client disconnected after HTTP {}", response.getStatus());
                return null;
            }
            LOG.warn("Video content write failed after HTTP {} ({}): {}", response.getStatus(),
                    response.getHeader(HttpHeaders.CONTENT_RANGE), failure.getClass().getName());
            // Let the container terminate a genuinely failed stream.
            throw failure;
        }
        ResponseEntity.BodyBuilder errorResponse = ResponseEntity.internalServerError();
        if (source) errorResponse.contentType(MediaType.APPLICATION_JSON);
        return error(errorResponse, "INTERNAL_ERROR", "The request could not be completed", false);
    }

    private static boolean sourceContent(HttpServletRequest request) {
        return request.getAttribute(HandlerMapping.BEST_MATCHING_HANDLER_ATTRIBUTE) instanceof HandlerMethod handler
                && VideoController.class.isAssignableFrom(handler.getBeanType()) && "content".equals(handler.getMethod().getName());
    }

    private ResponseEntity<ApiError> error(ResponseEntity.BodyBuilder response, String code, String message, boolean retryable) {
        String requestId = UUID.randomUUID().toString();
        return response.header("X-Request-ID", requestId).body(new ApiError(code, message, retryable, requestId));
    }
}

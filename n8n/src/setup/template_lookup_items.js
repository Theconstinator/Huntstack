// WHY: One item per CV variant with its template's request id (request_id + "_" + variant), so the next node can look each template up in Drive before any model call.
// UPSTREAM: "Check build_templates request" via the valid? IF. DOWNSTREAM: "Find template by request".
return $json.cvs.map(cv => ({ json: { variant: cv.variant, request_id: `${$json.request_id}_${cv.variant}` } }));

ARG PLANE_BACKEND_BASE=makeplane/plane-backend@sha256:90032ce088708889b60c00d491897916f4deb882facda27db59fd10fb68729ef
FROM ${PLANE_BACKEND_BASE}

LABEL org.ops-board.upstream-release="v1.4.2" \
      org.ops-board.upload-contract="empty-mime-sanitized-txt-v1" \
      org.ops-board.upstream-attachment-sha256="29e9f89fb261d205f3dfdcf53ff09c000b4eb3570844f855b47bb1c330275183"

COPY apply_patch.py check_patch.py /opt/ops-board-upload-patch/
RUN python /opt/ops-board-upload-patch/check_patch.py /code/plane/app/views/issue/attachment.py /code/plane/utils/path_validator.py \
    && python /opt/ops-board-upload-patch/apply_patch.py /code/plane/app/views/issue/attachment.py

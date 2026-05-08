(function () {
    const form = document.getElementById('filter-form');
    const limitInput = document.getElementById('limit');
    const fieldGroupsContainer = document.getElementById('field-groups');
    const statusBox = document.getElementById('status');
    const countBox = document.getElementById('count');
    const outputArea = document.getElementById('file-output');
    const resetButton = document.getElementById('reset-button');
    const bodyEl = document.body;

    const defaultLimit = parseInt(bodyEl.getAttribute('data-default-limit') || '250', 10);
    const maxLimit = parseInt(bodyEl.getAttribute('data-max-limit') || '2000', 10);

    fetch('api/fields.php')
        .then((response) => {
            if (!response.ok) {
                throw new Error('Unable to load field definitions');
            }
            return response.json();
        })
        .then((data) => {
            if (!Array.isArray(data.categories)) {
                throw new Error('Malformed field definition payload');
            }
            renderFieldGroups(data.categories);
            limitInput.value = String(data.default_limit ?? defaultLimit);
            if (maxLimit && limitInput) {
                limitInput.setAttribute('max', String(data.max_limit ?? maxLimit));
            }
            if (Array.isArray(data.warnings) && data.warnings.length > 0) {
                setStatus(data.warnings[0], true);
            }
        })
        .catch((error) => {
            setStatus(error.message, true);
        });

    form.addEventListener('submit', (event) => {
        event.preventDefault();
        runQuery();
    });

    resetButton.addEventListener('click', () => {
        Array.from(fieldGroupsContainer.querySelectorAll('select[data-field-id]')).forEach((select) => {
            select.value = '';
        });
        Array.from(fieldGroupsContainer.querySelectorAll('select[data-time-part]')).forEach((select) => {
            select.value = '';
        });
        outputArea.value = '';
        countBox.textContent = 'Waiting for a query...';
        setStatus('Selections cleared.', false);
    });

    function renderFieldGroups(categories) {
        fieldGroupsContainer.innerHTML = '';

        categories.forEach((category) => {
            const wrapper = document.createElement('fieldset');
            wrapper.className = 'field-group';

            const legend = document.createElement('legend');
            legend.textContent = category.label || category.id || 'Fields';
            wrapper.appendChild(legend);

            const fields = Array.isArray(category.fields) ? category.fields : [];
            fields.forEach((field) => {
                if (!field.id) {
                    return;
                }

                const item = document.createElement('div');
                item.className = 'field-item';

                const label = document.createElement('label');
                label.className = 'field-label';
                label.textContent = field.label || field.id;
                item.appendChild(label);

                if (field.control === 'time' && field.time) {
                    const timeBlock = document.createElement('div');
                    timeBlock.className = 'time-group';

                    const hourSelect = createSelect(field.time.hours || [], field.time.hourField, 'Hour');
                    hourSelect.dataset.timePart = 'hour';

                    const minuteSelect = createSelect(field.time.minutes || [], field.time.minuteField, 'Minute');
                    minuteSelect.dataset.timePart = 'minute';

                    timeBlock.appendChild(hourSelect);
                    timeBlock.appendChild(minuteSelect);
                    item.appendChild(timeBlock);
                } else {
                    const select = createSelect(field.options || [], field.id, 'Any');
                    item.appendChild(select);
                }

                wrapper.appendChild(item);
            });

            fieldGroupsContainer.appendChild(wrapper);
        });
    }

    function createSelect(options, fieldId, placeholderLabel) {
        const select = document.createElement('select');
        select.className = 'field-select';
        if (fieldId) {
            select.dataset.fieldId = fieldId;
        }

        const placeholder = document.createElement('option');
        placeholder.value = '';
        placeholder.textContent = placeholderLabel || 'Any';
        select.appendChild(placeholder);

        options.forEach((value) => {
            const option = document.createElement('option');
            option.value = value;
            option.textContent = value;
            select.appendChild(option);
        });

        return select;
    }

    async function runQuery() {
        const limitValue = Math.min(Math.max(parseInt(limitInput.value || String(defaultLimit), 10) || defaultLimit, 1), maxLimit);
        limitInput.value = String(limitValue);

        const filters = [];
        fieldGroupsContainer.querySelectorAll('select[data-field-id]').forEach((select) => {
            const fieldId = select.dataset.fieldId;
            if (!fieldId) {
                return;
            }
            const value = select.value;
            if (!value) {
                return;
            }
            filters.push({ id: fieldId, value });
        });

        if (filters.length === 0) {
            setStatus('Select at least one field before running the query.', true);
            countBox.textContent = 'No filters selected';
            return;
        }

        setStatus('Running query...', false);
        countBox.textContent = 'Running...';
        outputArea.value = '';

        try {
            const response = await fetch('api/query.php', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ filters, limit: limitValue }),
            });

            if (!response.ok) {
                const errorPayload = await safeJson(response);
                const message = [errorPayload.error, errorPayload.details]
                    .filter(Boolean)
                    .join(' — ');
                throw new Error(message || 'Query failed');
            }

            const payload = await response.json();
            const files = Array.isArray(payload.files) ? payload.files.filter(Boolean) : [];
            const count = typeof payload.count === 'number' ? payload.count : files.length;

            countBox.textContent = `Count: ${count}`;
            outputArea.value = buildOutput(count, files);

            if (payload.limit_reached) {
                setStatus(`Returned top ${files.length} of ${count}. Increase limit to retrieve more.`, false);
            } else {
                setStatus(`Query complete. ${files.length} file(s) returned.`, false);
            }
        } catch (error) {
            setStatus(error.message || String(error), true);
            countBox.textContent = 'Query failed';
        }
    }

    function buildOutput(count, files) {
        const lines = [`Count: ${count}`];
        return lines.concat(files).join('\n');
    }

    async function safeJson(response) {
        try {
            return await response.json();
        } catch (_) {
            return {};
        }
    }

    function setStatus(message, isError) {
        statusBox.textContent = message;
        statusBox.classList.toggle('error', Boolean(isError));
    }
})();

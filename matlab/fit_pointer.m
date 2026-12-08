function results = fit_pointer(csvDir)
%FIT_POINTER  The four pointer models of gui_world_model/pointer.py, refit in MATLAB with leave-one-episode-out errors.
%   results = fit_pointer('csv') reads samples.csv and reports.csv written by
%       python -m gui_world_model.pointer report --csv-dir csv
%   (or `python -m gui_world_model.pointer demo --csv-dir csv` for synthetic data). Base MATLAB only, no toolbox; it also runs in GNU Octave.
%   Report slices in samples.csv are 0-based and half-open [first, end): MATLAB rows first+1 .. end.
%
%   Models, per screen axis, for the motion between two pointer observations (fractions of the screen):
%     span     dx = U / span                    the calibrated mapping Ode deploys, without its seen-point line
%     linear   dx = k U
%     affine   dx = k U - b S                   S = moves started (a fixed loss each time the pointer starts)
%     dynamic  dx = g0 U + g1 V(tau)            V = units weighted by a first-order filtered report speed
%   After the grid, fminsearch refines tau for the dynamic model on all data (continuous, base MATLAB).

samples = read_csv(fullfile(csvDir, 'samples.csv'));
reports = read_csv(fullfile(csvDir, 'reports.csv'));
taus = [0 0.02 0.04 0.08 0.12 0.16 0.24 0.32 0.48 0.64 1.0 1.6];
models = {'span', 'linear', 'affine', 'dynamic'};
profiles = unique(samples.profile);
results = struct('profile', {}, 'median_px', {}, 'p90_px', {}, 'tau_s', {}, 'tau_refined_s', {});

for p = 1:numel(profiles)
    keep = strcmp(samples.profile, profiles{p});
    S = subset(samples, keep);
    R = subset(reports, strcmp(reports.profile, profiles{p}));
    [U, starts, V] = features(S, R, taus);
    dy = [S.found_x - S.start_x, S.found_y - S.start_y];
    span = [S.span_w, S.span_h];
    episodes = unique(S.episode);
    fprintf('\n%s: %d episodes, %d samples\n', profiles{p}, numel(episodes), numel(S.episode));
    medians = nan(1, numel(models));
    p90s = nan(1, numel(models));
    if numel(episodes) >= 3
        for m = 1:numel(models)
            err = [];
            for e = episodes'
                test = S.episode == e;
                fit = fit_model(models{m}, U(~test, :), starts(~test, :), V(~test, :, :), dy(~test, :), taus);
                guess = predict(fit, U(test, :), starts(test, :), V(test, :, :), span(test, :), taus);
                position = min(1, max(0, [S.start_x(test), S.start_y(test)] + guess));
                miss = position - [S.found_x(test), S.found_y(test)];
                err = [err; hypot(miss(:, 1) .* S.width(test), miss(:, 2) .* S.height(test))]; %#ok<AGROW>
            end
            err = err(~isnan(err));
            medians(m) = percentile(err, 0.5);
            p90s(m) = percentile(err, 0.9);
            fprintf('  %-8s held-out median %6.2f px   p90 %6.2f px   (n=%d)\n', models{m}, medians(m), p90s(m), numel(err));
        end
    else
        fprintf('  fewer than 3 episodes: no held-out error\n');
    end
    best = fit_model('dynamic', U, starts, V, dy, taus);
    refined = fminsearch(@(logtau) dynamic_sse(exp(logtau), S, R, dy), log(max(best.tau, 0.01)));
    refined = exp(refined);
    for a = 1:2
        steady = sum(best.params{a});
        fprintf('  dynamic axis %d: tau %.2f s (refined %.3f s), %.1f units across at speed, rest gain %.3f\n', ...
            a, best.tau, refined, 1 / steady, best.params{a}(1) / steady);
    end
    results(end + 1) = struct('profile', profiles{p}, 'median_px', medians, 'p90_px', p90s, ...
                              'tau_s', best.tau, 'tau_refined_s', refined); %#ok<AGROW>
end
end

function [U, starts, V] = features(S, R, taus)
% Units moved (U), signed move starts and speed-weighted units (V) per sample, axis and tau.
n = numel(S.episode);
U = zeros(n, 2);
V = zeros(n, 2, numel(taus));
starts = [S.starts_x, S.starts_y];
for e = unique(S.episode)'
    rows = find(R.episode == e);
    [~, order] = sort(R.index(rows));
    rows = rows(order);
    speed = zeros(numel(rows), numel(taus));
    for k = 1:numel(taus)
        speed(:, k) = filtered_speed(R.t_s(rows), R.dx(rows), R.dy(rows), R.period_s(rows), taus(k));
    end
    for i = find(S.episode == e)'
        slice = (S.first(i) + 1):S.end(i);
        dx = R.dx(rows(slice)) * S.axis_x(i);
        dyy = R.dy(rows(slice)) * S.axis_y(i);
        U(i, :) = [sum(dx), sum(dyy)];
        for k = 1:numel(taus)
            weight = speed(slice, k) / 10;  % units per 40 ms at the default pace
            V(i, :, k) = [sum(dx .* weight), sum(dyy .* weight)];
        end
    end
end
end

function state = filtered_speed(t, dx, dy, period, tau)
% First-order filtered report speed, as speeds() in gui_world_model/pointer.py: idle time decays it,
% each report's own interval pulls it toward that report's speed.
state = zeros(numel(t), 1);
current = 0;
for n = 1:numel(t)
    v = hypot(dx(n), dy(n)) * 0.040 / period(n);
    if tau <= 0
        current = v;
    else
        if n > 1
            idle = max(0, t(n) - t(n - 1) - period(n));
            current = current * exp(-idle / tau);
        end
        current = v + (current - v) * exp(-period(n) / tau);
    end
    state(n) = current;
end
end

function fit = fit_model(model, U, starts, V, dy, taus)
fit = struct('model', model, 'tau', NaN, 'k', 1, 'params', {{}});
if strcmp(model, 'span')
    return
end
if strcmp(model, 'dynamic')
    candidates = 1:numel(taus);
else
    candidates = 1;
end
bestError = inf;
for k = candidates
    params = cell(1, 2);
    total = 0;
    for a = 1:2
        X = columns(model, U(:, a), starts(:, a), squeeze_axis(V, a, k));
        params{a} = X \ dy(:, a);
        total = total + sum((X * params{a} - dy(:, a)) .^ 2);
    end
    if total < bestError
        bestError = total;
        fit.params = params;
        fit.k = k;
        fit.tau = taus(k);
    end
end
end

function guess = predict(fit, U, starts, V, span, taus) %#ok<INUSD>
guess = zeros(size(U));
for a = 1:2
    if strcmp(fit.model, 'span')
        guess(:, a) = U(:, a) ./ span(:, a);
    else
        guess(:, a) = columns(fit.model, U(:, a), starts(:, a), squeeze_axis(V, a, fit.k)) * fit.params{a};
    end
end
end

function X = columns(model, U, starts, V)
switch model
    case 'linear'
        X = U;
    case 'affine'
        X = [U, -starts];
    otherwise
        X = [U, V];
end
end

function v = squeeze_axis(V, a, k)
v = reshape(V(:, a, k), [], 1);
end

function total = dynamic_sse(tau, S, R, dy)
[U, ~, V] = features(S, R, tau);
total = 0;
for a = 1:2
    X = [U(:, a), V(:, a)];
    total = total + sum((X * (X \ dy(:, a)) - dy(:, a)) .^ 2);
end
end

function q = percentile(x, p)
% Linear interpolation between order statistics, as gui_world_model/pointer.py does (no Statistics Toolbox).
if isempty(x)
    q = NaN;
    return
end
x = sort(x(:));
position = (numel(x) - 1) * p + 1;
low = floor(position);
high = ceil(position);
q = x(low) + (x(high) - x(low)) * (position - low);
end

function out = subset(table, keep)
out = struct();
names = fieldnames(table);
for f = 1:numel(names)
    out.(names{f}) = table.(names{f})(keep);
end
end

function out = read_csv(path)
% A small CSV reader that works in MATLAB and Octave: numeric columns become doubles, others cell strings.
text = fileread(path);
lines = regexp(strtrim(text), '\r?\n', 'split');
names = strsplit(lines{1}, ',');
cells = cellfun(@(line) strsplit(line, ',', 'CollapseDelimiters', false), lines(2:end), 'UniformOutput', false);
cells = vertcat(cells{:});
out = struct();
for c = 1:numel(names)
    column = cells(:, c);
    numbers = str2double(column);
    if all(~isnan(numbers) | cellfun(@isempty, column))
        out.(names{c}) = numbers;
    else
        out.(names{c}) = column;
    end
end
end

<template>
	<div class="terminal-root">
		<!-- Top bar -->
		<div class="terminal-topbar">
			<div style="display:flex;align-items:center;gap:12px;">
				<button class="terminal-btn" @click="goBack">← Back</button>
				<span style="font-size:13px;color:#d1d5db;">
					Terminal — <span style="color:#4ade80;">{{ benchName }}</span>
				</span>
			</div>
			<div style="display:flex;align-items:center;gap:8px;">
				<span style="font-size:11px;color:#6b7280;">frappe@container</span>
				<button class="terminal-btn" @click="clearOutput">Clear</button>
			</div>
		</div>

		<!-- Output area -->
		<div class="terminal-output" ref="outputEl" @click="focusInput">
			<!-- Welcome -->
			<div style="color:#6b7280;font-size:12px;margin-bottom:12px;">
				Connected to: <span style="color:#4ade80;">{{ benchName }}</span><br />
				Working dir: <span style="color:#fbbf24;">{{ workdir }}</span><br />
				Type commands to run inside the container. Type <span style="color:#fff;">help</span> for tips.
			</div>

			<!-- History entries -->
			<div v-for="(entry, idx) in history" :key="idx" style="margin-bottom:12px;">
				<div class="terminal-prompt-line">
					<span style="color:#60a5fa;">frappe@bench</span>
					<span style="color:#6b7280;">:</span>
					<span style="color:#fbbf24;">{{ entry.workdir }}</span>
					<span style="color:#6b7280;">$</span>
					<span style="color:#f9fafb;margin-left:6px;">{{ entry.command }}</span>
				</div>
				<div v-if="entry.loading" style="color:#6b7280;margin-top:2px;font-style:italic;">Running...</div>
				<pre
					v-else-if="entry.output"
					class="terminal-output-pre"
					:style="{ color: entry.exit_code !== 0 ? '#f87171' : '#86efac' }"
				>{{ entry.output }}</pre>
			</div>

			<!-- Active input line -->
			<div class="terminal-prompt-line">
				<span style="color:#60a5fa;">frappe@bench</span>
				<span style="color:#6b7280;">:</span>
				<span style="color:#fbbf24;">{{ workdir }}</span>
				<span style="color:#6b7280;">$</span>
				<input
					ref="inputEl"
					v-model="currentCommand"
					@keydown="onKeyDown"
					:disabled="loading"
					class="terminal-input"
					autocomplete="off"
					autocorrect="off"
					autocapitalize="off"
					spellcheck="false"
					placeholder=""
				/>
				<span v-if="loading" style="color:#4ade80;margin-left:8px;">⟳</span>
			</div>
		</div>

		<!-- Error bar -->
		<div v-if="connectionError" class="terminal-error-bar">
			{{ connectionError }}
		</div>
	</div>
</template>

<script setup>
import { ref, reactive, nextTick, onMounted } from "vue";
import { useRoute, useRouter } from "vue-router";
import { createResource } from "frappe-ui";

const route = useRoute();
const router = useRouter();

const benchName = route.params.benchName;
const workdir = ref("/home/frappe/frappe-bench");
const currentCommand = ref("");
const history = ref([]);
const loading = ref(false);
const connectionError = ref("");
const outputEl = ref(null);
const inputEl = ref(null);

const cmdHistory = ref([]);
const cmdHistoryIdx = ref(-1);

const execCommand = createResource({
	url: "benchpress.api.exec_terminal_command",
});

onMounted(() => {
	focusInput();
});

function focusInput() {
	nextTick(() => inputEl.value?.focus());
}

function clearOutput() {
	history.value = [];
}

function goBack() {
	router.back();
}

async function runCommand() {
	const cmd = currentCommand.value.trim();
	if (!cmd) return;

	if (cmd === "clear") {
		clearOutput();
		currentCommand.value = "";
		return;
	}

	if (cmd === "help") {
		history.value.push({
			command: cmd,
			workdir: workdir.value,
			output: [
				"Tips:",
				"  cd <dir>       Change working directory (persists in session)",
				"  clear          Clear terminal  (also Ctrl+L)",
				"  bench ...      Run bench commands, e.g. bench --version",
				"  python ...     Run Python scripts",
				"  ↑ / ↓          Navigate command history",
			].join("\n"),
			exit_code: 0,
			loading: false,
		});
		currentCommand.value = "";
		await scrollToBottom();
		return;
	}

	const cdMatch = cmd.match(/^cd\s+(.*)$/);

	cmdHistory.value.unshift(cmd);
	if (cmdHistory.value.length > 100) cmdHistory.value.pop();
	cmdHistoryIdx.value = -1;

	const entry = reactive({
		command: cmd,
		workdir: workdir.value,
		output: "",
		exit_code: 0,
		loading: true,
	});
	history.value.push(entry);
	currentCommand.value = "";
	loading.value = true;
	connectionError.value = "";

	await scrollToBottom();

	try {
		const execCmd = cdMatch ? `cd ${cdMatch[1]} && pwd` : cmd;

		const result = await execCommand.submit({
			bench_name: benchName,
			command: execCmd,
			workdir: workdir.value,
		});

		entry.loading = false;
		entry.exit_code = result.exit_code ?? 0;

		if (cdMatch && result.exit_code === 0) {
			const newDir = result.output.trim();
			if (newDir) workdir.value = newDir;
			entry.output = "";
		} else {
			entry.output = result.output ?? "";
		}
	} catch (err) {
		entry.loading = false;
		entry.exit_code = 1;
		const msg = err.messages?.[0]?.message || err.message || "Error executing command";
		entry.output = msg;
		connectionError.value = msg;
	} finally {
		loading.value = false;
		await scrollToBottom();
		focusInput();
	}
}

function onKeyDown(e) {
	if (e.key === "Enter") {
		runCommand();
	} else if (e.key === "ArrowUp") {
		e.preventDefault();
		if (cmdHistoryIdx.value < cmdHistory.value.length - 1) {
			cmdHistoryIdx.value++;
			currentCommand.value = cmdHistory.value[cmdHistoryIdx.value];
		}
	} else if (e.key === "ArrowDown") {
		e.preventDefault();
		if (cmdHistoryIdx.value > 0) {
			cmdHistoryIdx.value--;
			currentCommand.value = cmdHistory.value[cmdHistoryIdx.value];
		} else {
			cmdHistoryIdx.value = -1;
			currentCommand.value = "";
		}
	} else if (e.key === "l" && e.ctrlKey) {
		e.preventDefault();
		clearOutput();
	}
}

async function scrollToBottom() {
	await nextTick();
	if (outputEl.value) {
		outputEl.value.scrollTop = outputEl.value.scrollHeight;
	}
}
</script>

<style scoped>
.terminal-root {
	display: flex;
	flex-direction: column;
	height: 100%;
	min-height: 0;
	background: #030712 !important;
	color: #4ade80;
	font-family: "JetBrains Mono", "Fira Code", "Cascadia Code", Consolas, "Courier New", monospace;
	font-size: 13px;
}

.terminal-topbar {
	display: flex;
	align-items: center;
	justify-content: space-between;
	padding: 8px 16px;
	background: #111827;
	border-bottom: 1px solid #1f2937;
	flex-shrink: 0;
}

.terminal-btn {
	background: transparent;
	border: 1px solid #374151;
	border-radius: 4px;
	color: #9ca3af;
	font-size: 11px;
	padding: 3px 8px;
	cursor: pointer;
	font-family: inherit;
}

.terminal-btn:hover {
	background: #1f2937;
	color: #f9fafb;
}

.terminal-output {
	flex: 1;
	overflow-y: auto;
	padding: 16px;
	min-height: 0;
	cursor: text;
}

.terminal-prompt-line {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 3px;
	line-height: 1.6;
}

.terminal-output-pre {
	margin: 2px 0 0 0;
	padding: 0;
	white-space: pre-wrap;
	word-break: break-all;
	font-family: inherit;
	font-size: inherit;
	line-height: 1.5;
	background: transparent;
	border: none;
}

.terminal-input {
	flex: 1;
	background: transparent;
	border: none;
	outline: none;
	color: #f9fafb;
	font-family: inherit;
	font-size: inherit;
	caret-color: #4ade80;
	margin-left: 6px;
	min-width: 0;
}

.terminal-input:disabled {
	opacity: 0.5;
}

.terminal-error-bar {
	flex-shrink: 0;
	padding: 6px 16px;
	background: #1c0a0a;
	border-top: 1px solid #7f1d1d;
	color: #f87171;
	font-size: 12px;
}
</style>

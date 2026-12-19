// unix-exec-helper: the Linux half of unix-exec.exe.
//
//   unix-exec-helper SOCKET PROGRAM [ARGS...]
//
// Connects to the Unix socket unix-exec.exe listens on, makes it standard
// input and output, and runs PROGRAM (found on PATH). Wine can't hand a
// Windows pipe to a Linux program, so unix-exec.exe relays its pipes through
// the socket.
//
// PROGRAM is terminated when unix-exec.exe exits, as when the app ends an SSH
// tunnel (ssh -N doesn't read its input, so it wouldn't notice otherwise).

#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

int main(int argc, char **argv)
{
	if (argc < 3) {
		fprintf(stderr, "usage: unix-exec-helper SOCKET PROGRAM [ARGS...]\n");
		return 127;
	}

	// Kept across exec. The parent is the thread in unix-exec.exe that waits
	// for us; if it's already gone, so is unix-exec.exe.
	pid_t parent = getppid();
	if (prctl(PR_SET_PDEATHSIG, SIGTERM) < 0 || getppid() != parent) return 127;

	struct sockaddr_un addr = {.sun_family = AF_UNIX};
	if (strlen(argv[1]) >= sizeof(addr.sun_path)) {
		fprintf(stderr, "unix-exec-helper: socket path too long\n");
		return 127;
	}
	strcpy(addr.sun_path, argv[1]);

	int fd = socket(AF_UNIX, SOCK_STREAM, 0);
	if (fd < 0 || connect(fd, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
		perror("unix-exec-helper: connect");
		return 127;
	}
	if (dup2(fd, 0) < 0 || dup2(fd, 1) < 0) {
		perror("unix-exec-helper: dup2");
		return 127;
	}
	if (fd > 1) close(fd);

	execvp(argv[2], argv + 2);
	fprintf(stderr, "unix-exec-helper: %s: ", argv[2]);
	perror("");
	return 127;
}

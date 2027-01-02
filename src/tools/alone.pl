# perl alone.pl <program> <words…>: starts it on a network of its own, which has nothing but this machine's loopback. Every
# connection to anywhere else fails at once, whoever tries it. Files, processes and Docker's socket stay as they are.
# Needs no rights: Linux lets everybody do that in a user namespace of their own.
use strict;
use warnings;

my $UNSHARE = 272;    # its number on x86_64
my $NEW_USER = 0x10000000;
my $NEW_NETWORK = 0x40000000;
my $SET_FLAGS = 0x8914;    # SIOCSIFFLAGS
my $UP = 1 | 64;           # IFF_UP and IFF_RUNNING

my $help = "The gates run without the internet, which needs a user namespace.\n"
  . "In a container, Docker refuses it.\n"
  . "On Ubuntu, this allows it until the next start: sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0\n";

sub put {
  my ($file, $text) = @_;
  open(my $to, '>', $file) or die "$file: $!\n$help";
  defined syswrite($to, $text) or die "$file: $!\n$help";
  close $to;
}

my ($user, $group) = ($>, $) + 0);
syscall($UNSHARE, $NEW_USER | $NEW_NETWORK) == 0 or die "There is no network of its own: $!\n$help";
put('/proc/self/setgroups', 'deny');
put('/proc/self/uid_map', "$user $user 1");
put('/proc/self/gid_map', "$group $group 1");
socket(my $any, 2, 2, 0) or die "There is no socket: $!\n";
my $loopback = pack('a16 s x22', 'lo', $UP);
ioctl($any, $SET_FLAGS, $loopback) or die "The loopback doesn't start: $!\n$help";
exec { $ARGV[0] } @ARGV or die "$ARGV[0]: $!\n";

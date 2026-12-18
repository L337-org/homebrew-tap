# Written by scripts/publish.py from projects.yaml and templates/formula.rb.in.  An edit here is
# replaced by the next publish run, so change one of those instead.
class QuaffedTesting < Formula
  desc "Structural, asserted, atomic file editor"
  homepage "https://github.com/L337-org/quaffed"
  url "https://github.com/L337-org/quaffed/releases/download/v0.1.2/quaffed-0.1.2-macos-universal.tar.gz"
  version "0.1.2"
  sha256 "ce005b491bed1432392acd94e5a9d3c248168eb5b8ca2785b61e68965ec9370d"
  license "GPL-3.0-or-later"

  depends_on :macos

  conflicts_with "quaffed", because: "both install the same commands"

  def install
    bin.install "quaff"
  end

  test do
    system bin/"quaff", "--version"
  end
end
